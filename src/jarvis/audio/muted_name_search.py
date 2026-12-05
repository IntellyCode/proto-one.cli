import time
from collections.abc import Callable
from concurrent.futures import Future

import numpy as np
from loguru import logger

from jarvis.audio.foreground_gate import ForegroundGate
from jarvis.audio.mic_stream import SAMPLE_RATE
from jarvis.audio.name_gate import NameGate
from jarvis.audio.silence_log import SilenceLog
from jarvis.audio.streaming_transcriber import MIN_SILENCE_S, StreamingTranscriber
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
    audio; the non-speech stretches of at least 200 ms travel with that audio. `feed` matches the
    batch tokens with `gate` once they arrive, and a segment that has already reopened skips its
    batch pass.

    A segment that reaches `muted_window_s` rolls over: a new transcription generation starts
    `wake_back_s` before the roll under the same utterance id, the name gate starts again, and
    the window's retained audio goes to one batch pass. The batch pass of a window covers the
    retained audio, at most `wake_window_s`, stamped from its first retained sample.

    `hear(tokens)` takes one partial of that generation. It corrects and matches the tokens that
    arrived since the last search with `gate`. A hit wakes when `foreground` admits the retained
    audio from the hit's sentence start to its end; the search goes on past a hit it refuses. A
    hit from a partial or from the batch pass that wakes cuts
    the retained audio from `hit.keep_start_ts`, reopens `buffer` with that audio, begins the
    generation again there, resets `speech_hysteresis`, publishes `SpeechStarted`, `SpeechStopped`
    and the `SpeechSegment` from `hit.keep_start_ts` to the offset when the segment had stopped,
    and publishes `NameHeard`. A hit that arrives while speech continues publishes the
    `SpeechSegment` of the retained audio from `hit.keep_start_ts` to the audio's end and sets
    `resume_ts` to that end; `SpeechInput` starts the continuing segment there.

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
        foreground: ForegroundGate,
        addressing: Callable[[str], bool],
    ):
        self._bus = bus
        self._foreground = foreground
        self._buffer = buffer
        self._transcriber = transcriber
        self._vad = vad
        self._speech_hysteresis = speech_hysteresis
        self._gate = NameGate(listen, lexicon, addressing)
        self._hysteresis = VadHysteresis(config.vad_start, config.vad_stop)
        self._utterance_id: str | None = None
        self._preroll_s = listen.preroll_s
        self._pause_s = listen.muted_pause_s
        self._window_s = listen.muted_window_s
        self._back_s = listen.wake_back_s
        self._onset_ts = 0.0
        self._start_ts = 0.0
        self._offset_ts: float | None = None
        self.resume_ts: float | None = None
        self._streaming = False
        self._batch: tuple[str, Future[list[Token]]] | None = None
        self._silences = SilenceLog()

    def feed(self, block: np.ndarray, ts: float, rms: float):
        """Retains one muted block and streams its segment to the transcriber."""
        self._buffer.push(block, ts)
        self._hear_batch()
        prob = self._vad.probability(block)
        self._bus.publish(VadFrame(ts=ts, prob=prob, rms=rms, muted=True))
        edge = self._hysteresis.update(prob, ts)
        if edge == "start" and not self._streaming:
            self._gate.reset()
            self._utterance_id = new_id("U")
            self._batch = None
            self._onset_ts = self._hysteresis.edge_ts
            self._start_ts = self._onset_ts - self._preroll_s
            self._silences.clear()
            self._transcriber.begin(self._utterance_id, self._start_ts)
            self._transcriber.feed(self._buffer.slice(self._start_ts))
            self._streaming = True
        elif self._streaming:
            self._transcriber.feed(block)
        if edge == "start":
            self._silences.close(self._hysteresis.edge_ts)
            self._offset_ts = None
        elif edge == "stop":
            self._offset_ts = self._hysteresis.edge_ts
            self._silences.start = self._hysteresis.edge_ts
        end_ts = ts + len(block) / SAMPLE_RATE
        if self._streaming and end_ts - self._start_ts >= self._window_s:
            self._roll(end_ts)
        if self._streaming and self._offset_ts is not None:
            if end_ts - self._offset_ts >= self._pause_s:
                self._transcriber.flush()
                self._streaming = False
                audio, start_ts = self._retained()
                silences = self._silences.to(start_ts + len(audio) / SAMPLE_RATE)
                batch = self._transcriber.batch(audio, start_ts, silences)
                self._batch = (self._utterance_id, batch)

    @property
    def pending(self) -> bool:
        """Whether a muted segment's name search holds an utterance id."""
        return self._utterance_id is not None

    def hear(self, tokens: list[Token]):
        """Reopens the utterance with the kept audio when the tokens hold the owner's name."""
        if self._utterance_id is None:
            return
        hit = self._gate.match_new(tokens, "streaming")
        if hit is not None:
            self._reopen(hit)

    def reset(self):
        """Clears the segment in progress and returns the VAD edge to silence."""
        self._gate.reset()
        self._utterance_id = None
        self._offset_ts = None
        self.resume_ts = None
        self._streaming = False
        self._batch = None
        self._hysteresis.reset()
        self._silences.clear()

    def _open_silences(self, end_ts: float) -> list[tuple[float, float]]:
        """Returns the segment's silences with the open stretch closed at `end_ts`."""
        silences = list(self._silences.stretches)
        start = self._silences.start
        if start is not None and end_ts - start >= MIN_SILENCE_S:
            silences.append((start, end_ts))
        return silences

    def _retained(self) -> tuple[np.ndarray, float]:
        """Returns the segment's retained audio and the time of its first sample."""
        first_ts = self._buffer.first_ts
        start_ts = self._start_ts if first_ts is None else max(self._start_ts, first_ts)
        return self._buffer.slice(start_ts), start_ts

    def _roll(self, end_ts: float):
        """Starts a new transcription `wake_back_s` before `end_ts` and queues its batch pass."""
        audio, start_ts = self._retained()
        silences = [
            (start, end) for start, end in self._open_silences(end_ts) if end > start_ts
        ]
        new_start = end_ts - self._back_s
        self._gate.reset()
        self._start_ts = new_start
        self._transcriber.begin(self._utterance_id, new_start)
        self._batch = (self._utterance_id, self._transcriber.batch(audio, start_ts, silences))
        self._transcriber.feed(self._buffer.slice(new_start))
        self._silences.stretches = [
            (max(a, new_start), b) for a, b in self._silences.stretches if b > new_start
        ]
        if self._silences.start is not None and self._silences.start < new_start:
            self._silences.start = new_start
        logger.debug(
            "Muted segment rolls over: window_s={:.0f} utterance={}",
            self._window_s,
            self._utterance_id,
        )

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
        tokens = future.result()
        hit = self._gate.match(tokens, "batch")
        if hit is not None:
            self._reopen(hit)

    def _reopen(self, hit: NameHit):
        span = self._buffer.slice(hit.sentence_start_ts)
        span = span[: round((hit.end_ts - hit.sentence_start_ts) * SAMPLE_RATE)]
        if not self._foreground.admits(span, "name"):
            return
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
        else:
            end_ts = hit.keep_start_ts + len(audio) / SAMPLE_RATE
            self._bus.publish(
                SpeechSegment(
                    ts=now,
                    utterance_id=utterance_id,
                    segment_id=new_id("SG"),
                    start_ts=hit.keep_start_ts,
                    end_ts=end_ts,
                    samples=audio,
                )
            )
            self.resume_ts = end_ts
        self._bus.publish(NameHeard(ts=now, utterance_id=utterance_id, hit=hit))
