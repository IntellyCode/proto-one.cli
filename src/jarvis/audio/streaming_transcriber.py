import queue
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from loguru import logger

from jarvis.audio.mic_stream import SAMPLE_RATE
from jarvis.audio.words import tokens_from_aligned, words_from_tokens
from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.weights import Weights
from jarvis.contracts.records.word import Word

if TYPE_CHECKING:
    from parakeet_mlx import BaseParakeet, StreamingParakeet

PARAKEET_DIR = "parakeet-tdt-0.6b-v3"
PARAKEET_REPO = "mlx-community/parakeet-tdt-0.6b-v3"
PARAKEET_REVISION = "ed2b7e8c15f9aaa0b5772e2efb986255eaef7e15"
STOP_TIMEOUT_S = 5.0
MIN_SILENCE_S = 0.2
ENCODER_FRAME_S = 0.08
CHUNK_S = 1.0
"""The seconds of audio of one streamed partial, which also time the first words of a turn."""
CONTEXT = (256, 256)
"""Parakeet's streaming context, in encoder frames to the left and right."""
WINDOW_S = 30.0
"""The longest audio a final pass transcribes in one window, in seconds."""
OVERLAP_S = 2.0
"""The audio a window boundary repeats on the next window, in seconds."""


class StreamingTranscriber:
    """Parakeet speech-to-text on the `stt` thread: streaming partials and a batch final pass.

    The model loads, streams and transcribes only on the `stt` thread, which runs jobs in
    submission order. `feed` cuts the utterance audio into fixed `chunk_s` chunks and queues one
    partial job per chunk; each partial job reports the running transcript through `on_partial`.
    A partial job that finds further partial jobs of its generation already queued transcribes
    their audio in one pass. `begin` and `abandon` start a new generation, and queued partial
    jobs of an earlier generation are dropped. `final` runs one greedy batch pass on a stretch of
    the utterance in bounded windows, after closing a stream of an earlier generation; the final
    carries every token with its confidence, and `mean_confidence` is the mean token confidence.
    A stream's partial words hold the utterance clock over its first `timed_s` seconds.
    Implements `Recognizer`.
    """

    NAME = "parakeet"

    def __init__(
        self,
        model_dir: Path,
        chunk_s: float = CHUNK_S,
        context: tuple[int, int] = CONTEXT,
        window_s: float = WINDOW_S,
        overlap_s: float = OVERLAP_S,
    ):
        self._model_dir = model_dir
        self._chunk_samples = round(chunk_s * SAMPLE_RATE)
        self._context = context
        self._window_s = window_s
        self._overlap_s = overlap_s
        self._jobs: queue.SimpleQueue[Callable[[], None] | None] = queue.SimpleQueue()
        self._generation = 0
        self._utterance_id = ""
        self._start_ts = 0.0
        self._pending = np.zeros(0, dtype=np.float32)
        self._stream: StreamingParakeet | None = None
        self._stream_generation = -1
        self._stream_samples = 0
        self._thread: threading.Thread | None = None

    @property
    def weights(self) -> Weights:
        """Parakeet's snapshot, which fills `model_dir`; voice mode needs it."""
        return Weights(
            name=self.NAME,
            repo=PARAKEET_REPO,
            revision=PARAKEET_REVISION,
            folder=self._model_dir,
            missing=f"{self._model_dir} is missing; run `uv run jarvis fetch-models`",
        )

    def start(self, on_partial: Callable[[str, list[Word], list[Token], float], None]):
        """Starts the `stt` thread and blocks until the model has loaded.

        Args:
            on_partial: Receives the running raw text, words, tokens and the time of the last
                audio sample the transcript covers; runs on the `stt` thread.
        """
        self._on_partial = on_partial
        loaded: Future[None] = Future()
        self._thread = threading.Thread(target=self._run, args=(loaded,), name="stt", daemon=True)
        self._thread.start()
        loaded.result()

    @property
    def timed_s(self) -> float:
        """The stream length in seconds over which partial word times hold the utterance clock."""
        return self._context[0] * ENCODER_FRAME_S

    def begin(self, utterance_id: str, start_ts: float):
        """Starts a stream of utterance `utterance_id` whose first sample is at `start_ts`."""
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
            self._queue_partial(chunk)

    def flush(self):
        """Pads the pending audio with silence to a full chunk and queues its partial job."""
        if not len(self._pending):
            return
        padding = np.zeros(self._chunk_samples - len(self._pending), dtype=np.float32)
        self.feed(padding)

    def drain(self):
        """Queues a partial job for the pending audio at its own length, without padding.

        The pending audio is consumed, so the stream continues from the next fed audio.
        """
        if not len(self._pending):
            return
        chunk, self._pending = self._pending, np.zeros(0, dtype=np.float32)
        self._queue_partial(chunk)

    def _queue_partial(self, chunk: np.ndarray):
        """Queues a partial job for `chunk`, stamped with the time it was queued."""
        self._jobs.put(
            partial(self._partial, self._generation, self._start_ts, chunk, time.perf_counter())
        )

    def batch(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: Sequence[tuple[float, float]] = (),
    ) -> Future[list[Token]]:
        """Queues one greedy batch pass on `audio`, whose first sample is at wall-clock `start_ts`.

        The future holds the pass's tokens. `silences` holds the non-speech stretches inside
        `audio`. A queued pass of an earlier generation is cancelled when it reaches the head of
        the queue; the pass leaves the stream and the generation untouched.
        """
        future: Future[list[Token]] = Future()
        self._jobs.put(partial(self._batch, self._generation, start_ts, audio, future, silences))
        return future

    def final(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: Sequence[tuple[float, float]] = (),
    ) -> Future[FinalTranscript]:
        """Queues the batch pass on `audio`, utterance audio whose first sample is at `start_ts`.

        The future holds the pass's `FinalTranscript`, and the pass runs whatever begins after
        it is queued. `silences` holds the non-speech stretches inside `audio`, on the
        utterance's clock.
        """
        future: Future[FinalTranscript] = Future()
        self._jobs.put(
            partial(
                self._final,
                self._utterance_id,
                start_ts,
                audio,
                future,
                silences,
                time.perf_counter(),
            )
        )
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
        from parakeet_mlx import from_pretrained

        try:
            self._model: BaseParakeet = from_pretrained(str(self._model_dir))
        except Exception as error:
            loaded.set_exception(error)
            return
        logger.info("Parakeet loaded from {}", self._model_dir)
        loaded.set_result(None)
        while (job := self._jobs.get()) is not None:
            if not self._is_partial(job):
                job()
                continue
            audio, following, stopped = self._merge_partials(job)
            job.func(job.args[0], job.args[1], audio, job.args[3])
            if stopped:
                break
            if following is not None:
                following()
        self._close_stream()

    @staticmethod
    def _is_partial(job: Callable[[], None]) -> bool:
        """Returns whether `job` is a queued partial transcription, a four-argument job."""
        return isinstance(job, partial) and len(job.args) == 4

    def _merge_partials(self, first: partial) -> tuple[np.ndarray, Callable[[], None] | None, bool]:
        """Joins `first` with the partial jobs queued ahead of any other job.

        Returns the joined audio, the first job after the partial run, and whether the stop
        sentinel ended the run.
        """
        generation, _, chunk, _ = first.args
        chunks = [chunk]
        while True:
            try:
                following = self._jobs.get_nowait()
            except queue.Empty:
                return self._joined(chunks), None, False
            if following is None:
                return self._joined(chunks), None, True
            if self._is_partial(following) and following.args[0] == generation:
                chunks.append(following.args[2])
                continue
            return self._joined(chunks), following, False

    @staticmethod
    def _joined(chunks: list[np.ndarray]) -> np.ndarray:
        """Returns the chunks' audio as one array, logging a wide merge."""
        if len(chunks) == 1:
            return chunks[0]
        if len(chunks) > 4:
            logger.debug("Partial merged: chunks={}", len(chunks))
        return np.concatenate(chunks)

    def _partial(self, generation: int, start_ts: float, chunk: np.ndarray, submitted: float):
        started = time.perf_counter()
        if generation != self._generation:
            return
        if self._stream_generation != generation:
            self._close_stream()
            self._stream = self._model.transcribe_stream(context_size=self._context)
            self._stream.__enter__()
            self._stream_generation = generation
            self._stream_samples = 0
        import mlx.core as mx

        self._stream.add_audio(mx.array(chunk))
        self._stream_samples += len(chunk)
        if generation != self._generation:
            return
        result = self._stream.result
        self._on_partial(
            result.text,
            words_from_tokens(result.tokens, start_ts),
            tokens_from_aligned(result.tokens, start_ts),
            start_ts + self._stream_samples / SAMPLE_RATE,
        )
        logger.debug(
            "Partial pass done: utterance={} audio_s={:.2f} waited_s={:.3f} took_s={:.3f}",
            self._utterance_id,
            len(chunk) / SAMPLE_RATE,
            started - submitted,
            time.perf_counter() - started,
        )

    def _batch(
        self,
        generation: int,
        start_ts: float,
        audio: np.ndarray,
        future: Future[list[Token]],
        silences: Sequence[tuple[float, float]],
    ):
        if generation != self._generation:
            future.cancel()
            return
        try:
            _, _, tokens = self._windowed(audio, start_ts, silences)
        except Exception as error:
            future.set_exception(error)
            return
        future.set_result(tokens)

    def _final(
        self,
        utterance_id: str,
        start_ts: float,
        audio: np.ndarray,
        future: Future[FinalTranscript],
        silences: Sequence[tuple[float, float]],
        submitted: float,
    ):
        started = time.perf_counter()
        if self._stream_generation != self._generation:
            self._close_stream()
        try:
            text, words, tokens = self._windowed(audio, start_ts, silences)
        except Exception as error:
            future.set_exception(error)
            return
        logger.debug(
            "Final pass done: utterance={} audio_s={:.2f} waited_s={:.3f} took_s={:.3f}",
            utterance_id,
            len(audio) / SAMPLE_RATE,
            started - submitted,
            time.perf_counter() - started,
        )
        future.set_result(
            FinalTranscript(
                ts=time.time(),
                utterance_id=utterance_id,
                text=text,
                raw_text=text,
                words=words,
                tokens=tokens,
                corrections=[],
                t_start=start_ts,
                t_end=start_ts + len(audio) / SAMPLE_RATE,
                mean_confidence=float(np.mean([token.confidence for token in tokens]))
                if tokens
                else None,
            )
        )

    def _windowed(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: Sequence[tuple[float, float]],
    ) -> tuple[str, list[Word], list[Token]]:
        """Returns the windowed transcript of `audio` on the utterance's clock."""
        from jarvis.speech.windowed_pass import WindowedPass

        return WindowedPass(self._model, SAMPLE_RATE, self._window_s, self._overlap_s).run(
            audio, start_ts, silences
        )

    def _close_stream(self):
        if self._stream is not None:
            self._stream.__exit__(None, None, None)
            self._stream = None
            self._stream_generation = -1
