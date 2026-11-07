import asyncio
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from jarvis.audio.mic_stream import MicStream
from jarvis.audio.streaming_transcriber import StreamingTranscriber
from jarvis.audio.utterance_buffer import UtteranceBuffer
from jarvis.audio.vad_hysteresis import VadHysteresis
from jarvis.audio.vad_model import VadModel
from jarvis.bus import EventBus
from jarvis.config.audio_config import AudioConfig
from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.events.partial_transcript import PartialTranscript
from jarvis.contracts.events.speech_started import SpeechStarted
from jarvis.contracts.events.speech_stopped import SpeechStopped
from jarvis.contracts.events.vad_frame import VadFrame
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word
from jarvis.ids import new_id
from jarvis.lexicon.lexicon_matcher import LexiconMatcher

PARAKEET_DIR = "parakeet-tdt-0.6b-v3"


class SpeechInput:
    """Microphone capture, voice activity, utterance segmentation and speech-to-text.

    Every microphone block passes the mute gate first: while the user's `set_user_muted(True)`
    holds, while the half-duplex `set_muted(True)` holds, or while `playing()` returns true with
    `voice_barge_in` off, the block is dropped and published as a muted `VadFrame`, and the first
    dropped block abandons an utterance open at that moment. The two mutes are independent flags.
    Every other block is scored by Silero VAD on the event loop and published as `VadFrame`. A
    speech start opens an utterance with the pre-roll and publishes `SpeechStarted`; a speech stop
    publishes `SpeechStopped` and leaves the utterance open, so resumed speech continues the same
    utterance. The open utterance streams to Parakeet, and each raw partial result is published
    as `PartialTranscript` with its tokens. `flush()` closes the utterance and publishes its
    lexicon-corrected `FinalTranscript`. Implements `SpeechInputPort`.
    """

    def __init__(
        self,
        config: AudioConfig,
        models_dir: Path,
        bus: EventBus,
        lexicon: LexiconMatcher,
        playing: Callable[[], bool],
    ):
        self._config = config
        self._bus = bus
        self._lexicon = lexicon
        self._playing = playing
        self._muted = False
        self._user_muted = False
        self._mic = MicStream(config.input_device, self._on_block)
        self._vad = VadModel()
        self._hysteresis = VadHysteresis(config.vad_start, config.vad_stop)
        self._buffer = UtteranceBuffer(config.pre_roll_ms)
        self._transcriber = StreamingTranscriber(
            models_dir / PARAKEET_DIR, config.stt_chunk_s, config.stt_context
        )

    async def start(self):
        """Loads Parakeet on the `stt` thread, then opens the microphone."""
        self._loop = asyncio.get_running_loop()
        await asyncio.to_thread(self._transcriber.start, self._on_partial)
        self._mic.start()

    async def stop(self):
        """Closes the microphone, then ends the `stt` thread, which ends in every case."""
        try:
            self._mic.stop()
        finally:
            await asyncio.to_thread(self._transcriber.stop)

    def set_muted(self, muted: bool):
        """Drops microphone blocks before VAD while `muted` is true."""
        self._muted = muted

    def set_user_muted(self, muted: bool):
        """Drops microphone blocks before VAD while the user's mute `muted` is true."""
        self._user_muted = muted

    def set_barge_in_mode(self, active: bool):
        """Raises the speech-start threshold to `vad_barge_in` while `active` is true."""
        self._hysteresis.start_threshold = (
            self._config.vad_barge_in if active else self._config.vad_start
        )

    def recent_audio(self, seconds: float) -> np.ndarray:
        """Returns the last `seconds` of the current utterance as 16 kHz float32 samples."""
        return self._buffer.audio(seconds)

    async def flush(self) -> FinalTranscript:
        """Closes the current utterance, publishes its corrected final transcript and returns it.

        The greedy batch final passes through `LexiconMatcher.correct` on the event loop.
        """
        future = self._transcriber.finish(self._buffer.audio())
        self._buffer.clear()
        self._hysteresis.reset()
        final = self._lexicon.correct(await asyncio.wrap_future(future))
        self._bus.publish(final)
        return final

    def abandon(self):
        """Drops the current utterance."""
        self._transcriber.abandon()
        self._buffer.clear()
        self._hysteresis.reset()

    def _on_block(self, block: np.ndarray, ts: float):
        self._loop.call_soon_threadsafe(self._process, block, ts)

    def _on_partial(self, text: str, words: list[Word], tokens: list[Token]):
        self._loop.call_soon_threadsafe(self._publish_partial, text, words, tokens)

    def _process(self, block: np.ndarray, ts: float):
        rms = float(np.sqrt(np.mean(np.square(block))))
        if self._user_muted or self._muted or (self._playing() and not self._config.voice_barge_in):
            if self._buffer.utterance_id is not None:
                self.abandon()
            self._bus.publish(VadFrame(ts=ts, prob=0.0, rms=rms, muted=True))
            return
        self._buffer.push(block, ts)
        prob = self._vad.probability(block)
        self._bus.publish(VadFrame(ts=ts, prob=prob, rms=rms, muted=False))
        edge = self._hysteresis.update(prob, ts)
        if edge == "start" and self._buffer.utterance_id is None:
            self._buffer.begin(new_id("U"))
            self._transcriber.begin(self._buffer.utterance_id, self._buffer.start_ts)
            self._transcriber.feed(self._buffer.audio())
        elif self._buffer.utterance_id is not None:
            self._transcriber.feed(block)
        utterance_id = self._buffer.utterance_id
        edge_ts = self._hysteresis.edge_ts
        if edge == "start":
            self._bus.publish(SpeechStarted(ts=ts, utterance_id=utterance_id, onset_ts=edge_ts))
        elif edge == "stop":
            self._bus.publish(SpeechStopped(ts=ts, utterance_id=utterance_id, offset_ts=edge_ts))

    def _publish_partial(self, text: str, words: list[Word], tokens: list[Token]):
        if self._buffer.utterance_id is None:
            return
        self._bus.publish(
            PartialTranscript(
                ts=time.time(),
                utterance_id=self._buffer.utterance_id,
                text=text,
                words=words,
                tokens=tokens,
            )
        )
