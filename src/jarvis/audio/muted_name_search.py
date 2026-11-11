import time
from concurrent.futures import Future

import numpy as np
from loguru import logger

from jarvis.audio.mic_stream import SAMPLE_RATE
from jarvis.audio.name_gate import NameGate
from jarvis.audio.streaming_transcriber import StreamingTranscriber
from jarvis.audio.utterance_buffer import UtteranceBuffer
from jarvis.audio.vad_hysteresis import VadHysteresis
from jarvis.audio.vad_model import VadModel
from jarvis.bus import EventBus
from jarvis.config.audio_config import AudioConfig
from jarvis.config.listen_config import ListenConfig
from jarvis.contracts.events.name_heard import NameHeard
from jarvis.contracts.events.speech_segment import SpeechSegment
from jarvis.contracts.events.speech_started import SpeechStarted
from jarvis.contracts.events.speech_stopped import SpeechStopped
from jarvis.contracts.events.vad_frame import VadFrame
from jarvis.contracts.records.name_hit import NameHit
from jarvis.contracts.records.token import Token
from jarvis.ids import new_id
from jarvis.lexicon.lexicon_matcher import LexiconMatcher


class MutedNameSearch:
    """The name search that runs while the owner's listening gate is closed.

    `feed(block, ts, rms)` takes one microphone block. It appends the block to `buffer`'s
    retained window, scores it with `vad`, publishes a muted `VadFrame` and follows the VAD
    edge with `hysteresis`. A start opens a fresh utterance id at the edge's onset, begins a
    `transcriber` generation on the retained audio from `preroll_s` before that onset and feeds
    each later block; a stop records the segment's offset. A start within `muted_pause_s` of
    the offset continues the same generation, and a pause of `muted_pause_s` closes the segment
    with a flush of the transcriber's tail and queues one batch pass on the segment's retained
    audio; `feed` matches the batch tokens with `gate` once they arrive, and a segment that
    has already reopened skips its batch pass.

    `hear(tokens)` takes one partial of that generation. It corrects and matches the tokens
    with `gate`. A hit from a partial or from the batch pass cuts the retained audio from
    `hit.keep_start_ts`, reopens `buffer` with that audio, begins the generation again there,
    resets `speech_hysteresis`, publishes `SpeechStarted`, `SpeechStopped` and the
    `SpeechSegment` from `hit.keep_start_ts` to the offset when the segment had stopped, and
    publishes `NameHeard`.

    `reset()` clears the segment and returns the VAD edge to silence.
    """

    def __init__(
        self,
        config: AudioConfig,
        listen: ListenConfig,
        bus: EventBus,
        buffer: UtteranceBuffer,
        transcriber: StreamingTranscriber,
        vad: VadModel,
        speech_hysteresis: VadHysteresis,
        lexicon: LexiconMatcher,
    ):
        self._bus = bus
        self._buffer = buffer
        self._transcriber = transcriber
        self._vad = vad
        self._speech_hysteresis = speech_hysteresis
        self._gate = NameGate(listen, lexicon)
        self._hysteresis = VadHysteresis(config.vad_start, config.vad_stop)
        self._utterance_id: str | None = None
        self._preroll_s = listen.preroll_s
        self._pause_s = listen.muted_pause_s
        self._onset_ts = 0.0
        self._start_ts = 0.0
        self._offset_ts: float | None = None
        self._streaming = False
        self._batch: tuple[str, Future[list[Token]]] | None = None

    def feed(self, block: np.ndarray, ts: float, rms: float):
        """Retains one muted block and streams its segment to the transcriber."""
        self._buffer.push(block, ts)
        self._hear_batch()
        prob = self._vad.probability(block)
        self._bus.publish(VadFrame(ts=ts, prob=prob, rms=rms, muted=True))
        edge = self._hysteresis.update(prob, ts)
        if edge == "start" and not self._streaming:
            self._utterance_id = new_id("U")
            self._batch = None
            self._onset_ts = self._hysteresis.edge_ts
            self._start_ts = self._onset_ts - self._preroll_s
            self._transcriber.begin(self._utterance_id, self._start_ts)
            self._transcriber.feed(self._buffer.slice(self._start_ts))
            self._streaming = True
        elif self._streaming:
            self._transcriber.feed(block)
        if edge == "start":
            self._offset_ts = None
        elif edge == "stop":
            self._offset_ts = self._hysteresis.edge_ts
        if self._streaming and self._offset_ts is not None:
            if ts + len(block) / SAMPLE_RATE - self._offset_ts >= self._pause_s:
                self._transcriber.flush()
                self._streaming = False
                audio = self._buffer.slice(self._start_ts)
                batch = self._transcriber.batch(audio, self._start_ts)
                self._batch = (self._utterance_id, batch)

    def hear(self, tokens: list[Token]):
        """Reopens the utterance with the kept audio when the tokens hold the owner's name."""
        if self._utterance_id is None:
            return
        hit = self._gate.match(tokens, "streaming")
        if hit is not None:
            self._reopen(hit)

    def reset(self):
        """Clears the segment in progress and returns the VAD edge to silence."""
        self._utterance_id = None
        self._offset_ts = None
        self._streaming = False
        self._batch = None
        self._hysteresis.reset()

    def _hear_batch(self):
        if self._batch is None or not self._batch[1].done():
            return
        utterance_id, future = self._batch
        self._batch = None
        if future.cancelled() or utterance_id != self._utterance_id:
            return
        if (error := future.exception()) is not None:
            logger.warning("muted batch transcription failed: {}", error)
            return
        hit = self._gate.match(future.result(), "batch")
        if hit is not None:
            self._reopen(hit)

    def _reopen(self, hit: NameHit):
        utterance_id, self._utterance_id = self._utterance_id, None
        self._streaming = False
        self._batch = None
        audio = self._buffer.slice(hit.keep_start_ts)
        self._buffer.reopen(utterance_id, audio, hit.keep_start_ts)
        self._transcriber.begin(utterance_id, hit.keep_start_ts)
        self._transcriber.feed(audio)
        self._speech_hysteresis.reset()
        now = time.time()
        if not self._hysteresis.speaking:
            offset_ts = self._offset_ts or self._onset_ts
            self._bus.publish(
                SpeechStarted(ts=now, utterance_id=utterance_id, onset_ts=self._onset_ts)
            )
            self._bus.publish(SpeechStopped(ts=now, utterance_id=utterance_id, offset_ts=offset_ts))
            self._bus.publish(
                SpeechSegment(
                    ts=now,
                    utterance_id=utterance_id,
                    segment_id=new_id("SG"),
                    start_ts=hit.keep_start_ts,
                    end_ts=offset_ts,
                    samples=self._buffer.between(hit.keep_start_ts, offset_ts),
                )
            )
        self._bus.publish(NameHeard(ts=now, utterance_id=utterance_id, hit=hit))
