import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from functools import partial
from pathlib import Path

import mlx.core as mx
import numpy as np
from loguru import logger
from parakeet_mlx import BaseParakeet, StreamingParakeet, from_pretrained
from parakeet_mlx.audio import get_logmel

from jarvis.audio.mic_stream import SAMPLE_RATE
from jarvis.audio.words import tokens_from_aligned, words_from_tokens
from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word

STOP_TIMEOUT_S = 5.0


class StreamingTranscriber:
    """Parakeet speech-to-text on the `stt` thread: streaming partials and a batch final pass.

    The model loads, streams and transcribes only on the `stt` thread, which runs jobs in
    submission order. `feed` cuts the utterance audio into fixed `chunk_s` chunks and queues one
    partial job per chunk; each partial job reports the running transcript through `on_partial`.
    `begin`, `finish` and `abandon` start a new generation, and queued partial jobs of an earlier
    generation are dropped. `finish` closes the stream and runs one greedy batch pass on the whole
    utterance; the final carries every token with its confidence, and `mean_confidence` is the
    mean token confidence.
    """

    def __init__(self, model_dir: Path, chunk_s: float, context: tuple[int, int]):
        self._model_dir = model_dir
        self._chunk_samples = round(chunk_s * SAMPLE_RATE)
        self._context = context
        self._jobs: queue.SimpleQueue[Callable[[], None] | None] = queue.SimpleQueue()
        self._generation = 0
        self._utterance_id = ""
        self._start_ts = 0.0
        self._pending = np.zeros(0, dtype=np.float32)
        self._stream: StreamingParakeet | None = None
        self._stream_generation = -1
        self._thread: threading.Thread | None = None

    def start(self, on_partial: Callable[[str, list[Word], list[Token]], None]):
        """Starts the `stt` thread and blocks until the model has loaded.

        Args:
            on_partial: Receives the running raw text, words and tokens of the current utterance;
                runs on the `stt` thread.
        """
        self._on_partial = on_partial
        loaded: Future[None] = Future()
        self._thread = threading.Thread(target=self._run, args=(loaded,), name="stt", daemon=True)
        self._thread.start()
        loaded.result()

    def begin(self, utterance_id: str, start_ts: float):
        """Starts utterance `utterance_id`, whose first sample is at wall-clock `start_ts`."""
        self._generation += 1
        self._utterance_id = utterance_id
        self._start_ts = start_ts
        self._pending = np.zeros(0, dtype=np.float32)

    def feed(self, audio: np.ndarray):
        """Appends utterance audio and queues a partial job for every complete chunk."""
        self._pending = np.concatenate([self._pending, audio])
        while len(self._pending) >= self._chunk_samples:
            chunk = self._pending[: self._chunk_samples]
            self._pending = self._pending[self._chunk_samples :]
            self._jobs.put(partial(self._partial, self._generation, self._start_ts, chunk))

    def flush(self):
        """Pads the pending audio with silence to a full chunk and queues its partial job."""
        if not len(self._pending):
            return
        padding = np.zeros(self._chunk_samples - len(self._pending), dtype=np.float32)
        self.feed(padding)

    def batch(self, audio: np.ndarray, start_ts: float) -> Future[list[Token]]:
        """Queues one greedy batch pass on `audio`, whose first sample is at wall-clock `start_ts`.

        The future holds the pass's tokens. A queued pass of an earlier generation is cancelled
        when it reaches the head of the queue; the pass leaves the stream and the generation
        untouched.
        """
        future: Future[list[Token]] = Future()
        self._jobs.put(partial(self._batch, self._generation, start_ts, audio, future))
        return future

    def finish(self, audio: np.ndarray) -> Future[FinalTranscript]:
        """Queues the batch pass on `audio`, the whole utterance, and drops queued partial jobs."""
        self._generation += 1
        future: Future[FinalTranscript] = Future()
        self._jobs.put(partial(self._final, self._utterance_id, self._start_ts, audio, future))
        return future

    def abandon(self):
        """Drops the current utterance and its queued partial jobs."""
        self._generation += 1

    def stop(self):
        """Runs the queued jobs, then ends the `stt` thread.

        Waits at most `STOP_TIMEOUT_S` for the thread and logs a warning when it is still running.
        Returns at once before `start`; a second call finds the thread ended.
        """
        if self._thread is None:
            return
        self._jobs.put(None)
        self._thread.join(STOP_TIMEOUT_S)
        if self._thread.is_alive():
            logger.warning("stt thread still running {} s after stop", STOP_TIMEOUT_S)

    def _run(self, loaded: Future[None]):
        try:
            self._model: BaseParakeet = from_pretrained(str(self._model_dir))
        except Exception as error:
            loaded.set_exception(error)
            return
        logger.info("Parakeet loaded from {}", self._model_dir)
        loaded.set_result(None)
        while (job := self._jobs.get()) is not None:
            job()
        self._close_stream()

    def _partial(self, generation: int, start_ts: float, chunk: np.ndarray):
        if generation != self._generation:
            return
        if self._stream_generation != generation:
            self._close_stream()
            self._stream = self._model.transcribe_stream(context_size=self._context)
            self._stream.__enter__()
            self._stream_generation = generation
        self._stream.add_audio(mx.array(chunk))
        if generation != self._generation:
            return
        result = self._stream.result
        self._on_partial(
            result.text,
            words_from_tokens(result.tokens, start_ts),
            tokens_from_aligned(result.tokens, start_ts),
        )

    def _batch(
        self, generation: int, start_ts: float, audio: np.ndarray, future: Future[list[Token]]
    ):
        if generation != self._generation:
            future.cancel()
            return
        try:
            mel = get_logmel(mx.array(audio), self._model.preprocessor_config)
            result = self._model.generate(mel)[0]
        except Exception as error:
            future.set_exception(error)
            return
        future.set_result(tokens_from_aligned(result.tokens, start_ts))

    def _final(
        self,
        utterance_id: str,
        start_ts: float,
        audio: np.ndarray,
        future: Future[FinalTranscript],
    ):
        self._close_stream()
        try:
            mel = get_logmel(mx.array(audio), self._model.preprocessor_config)
            result = self._model.generate(mel)[0]
        except Exception as error:
            future.set_exception(error)
            return
        tokens = tokens_from_aligned(result.tokens, start_ts)
        future.set_result(
            FinalTranscript(
                ts=time.time(),
                utterance_id=utterance_id,
                text=result.text,
                raw_text=result.text,
                words=words_from_tokens(result.tokens, start_ts),
                tokens=tokens,
                corrections=[],
                t_start=start_ts,
                t_end=start_ts + len(audio) / SAMPLE_RATE,
                mean_confidence=float(np.mean([token.confidence for token in tokens]))
                if tokens
                else None,
            )
        )

    def _close_stream(self):
        if self._stream is not None:
            self._stream.__exit__(None, None, None)
            self._stream = None
            self._stream_generation = -1
