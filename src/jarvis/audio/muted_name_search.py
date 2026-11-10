import time

import numpy as np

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
    `transcriber` generation on the retained audio from that onset and feeds each later block
    while the segment speaks; a stop records the segment's offset.

    `hear(tokens)` takes one partial of that generation. It corrects and matches the tokens
    with `gate`;
    a hit cuts the retained audio from `hit.keep_start_ts`, reopens `buffer` with that audio,
    begins the generation again there, resets `speech_hysteresis`, publishes `SpeechStarted`,
    `SpeechStopped` and the `SpeechSegment` from `hit.keep_start_ts` to the offset when the
    segment had stopped, and publishes `NameHeard`.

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
        self._onset_ts = 0.0
        self._offset_ts: float | None = None

    def feed(self, block: np.ndarray, ts: float, rms: float):
        """Retains one muted block and streams its VAD segment to the transcriber."""
        self._buffer.push(block, ts)
        prob = self._vad.probability(block)
        self._bus.publish(VadFrame(ts=ts, prob=prob, rms=rms, muted=True))
        edge = self._hysteresis.update(prob, ts)
        if edge == "start":
            self._utterance_id = new_id("U")
            self._onset_ts = self._hysteresis.edge_ts
            self._offset_ts = None
            self._transcriber.begin(self._utterance_id, self._onset_ts)
            self._transcriber.feed(self._buffer.slice(self._onset_ts))
        elif self._utterance_id is not None and self._hysteresis.speaking:
            self._transcriber.feed(block)
        if edge == "stop":
            self._offset_ts = self._hysteresis.edge_ts

    def hear(self, tokens: list[Token]):
        """Reopens the utterance with the kept audio when the tokens hold the owner's name."""
        if self._utterance_id is None:
            return
        hit = self._gate.match(tokens)
        if hit is not None:
            self._reopen(hit)

    def reset(self):
        """Clears the segment in progress and returns the VAD edge to silence."""
        self._utterance_id = None
        self._offset_ts = None
        self._hysteresis.reset()

    def _reopen(self, hit: NameHit):
        utterance_id, self._utterance_id = self._utterance_id, None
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
