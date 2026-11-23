import asyncio
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import numpy as np
import sounddevice
from loguru import logger

from jarvis.audio.foreground_gate import ForegroundGate
from jarvis.audio.guard_stats import GuardStats
from jarvis.audio.mic_stream import SAMPLE_RATE, MicStream
from jarvis.audio.muted_name_search import MutedNameSearch
from jarvis.audio.sentence_fixer import SentenceFixer
from jarvis.audio.silence_log import SilenceLog
from jarvis.audio.streaming_transcriber import MIN_SILENCE_S, StreamingTranscriber
from jarvis.audio.utterance_buffer import UtteranceBuffer
from jarvis.audio.vad_hysteresis import EDGE_FRAMES, VadHysteresis
from jarvis.audio.vad_model import VadModel
from jarvis.bus import EventBus
from jarvis.config.audio_config import AudioConfig
from jarvis.config.listen_config import ListenConfig
from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.events.partial_transcript import PartialTranscript
from jarvis.contracts.events.speech_segment import SpeechSegment
from jarvis.contracts.events.speech_started import SpeechStarted
from jarvis.contracts.events.speech_stopped import SpeechStopped
from jarvis.contracts.events.vad_frame import VadFrame
from jarvis.contracts.events.voice_barge_in import VoiceBargeIn
from jarvis.contracts.records.correction import Correction
from jarvis.contracts.records.name_hit import NameHit
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word
from jarvis.ids import new_id
from jarvis.lexicon.lexicon_matcher import LexiconMatcher

PARAKEET_DIR = "parakeet-tdt-0.6b-v3"
NEAR_TIMED_S = 2.0
BARGE_WINDOW_S = 1.5
"""Sliding window of the barge-in sum; in echo dump 20261122-220226 the VAD marks the carved
voice as bursts of 120-220 ms spaced up to 1.4 s apart; one frame above the VAD stop
threshold opens a burst."""


class SpeechInput:
    """Microphone capture, voice activity, utterance segmentation and speech-to-text.

    Half-duplex gating comes first: while `set_muted(True)` holds, or while `playing()` returns
    true with echo listening off, the block is dropped and published as a muted `VadFrame`, and
    an utterance open at that moment is abandoned. While `user_muted()` returns true, with no
    utterance open, the block goes to `MutedNameSearch`, which keeps it in the retained window
    and searches it for the owner's name, corrected by the `names` matcher; the bus sees
    `VadFrame`s alone until a hit reopens one utterance and publishes `NameHeard`.
    While `set_transcribing(True)` holds, every block takes the ordinary path below whatever the
    gate, with no utterance held for the foreground gate; `name_admitted(hit)` asks the
    foreground gate about the sentence of a name hit.
    `set_echo_listening(active)` marks playback guarded by echo cancellation: activating drops an
    open utterance, and while it holds the cleaned blocks take the ordinary path below. A speech
    start during that playback that the foreground gate admits publishes `VoiceBargeIn` once,
    then its held events at once, when the VAD has marked `barge_in_ms` of speech within the
    last `BARGE_WINDOW_S` seconds (voiced time adds up across the short gaps the canceller
    carves into a voice); the utterance keeps all its audio from the candidate's first speech
    start, and a candidate with no speech for `BARGE_WINDOW_S` is dropped. Every other block is
    scored by Silero VAD on
    the event loop and published as `VadFrame`. A speech start opens an utterance with the
    pre-roll and publishes `SpeechStarted`; a speech stop publishes `SpeechStopped`, then the
    `SpeechSegment` from the latest start's onset to the stop's offset with its audio, and leaves
    the utterance open, so resumed speech continues the same utterance. Non-speech stretches of
    at least 200 ms are kept with the utterance and travel with its audio to the batch passes.
    The open utterance streams to Parakeet. When a partial within the stream's `timed_s` shows a
    sentence mark that a word follows, the audio up to the gap after the mark takes a batch pass
    whose transcript `SentenceFixer` keeps as a fixed sentence, and the stream starts again at
    that cut; one such pass runs at a time. A stream that comes within 2 s of `timed_s` with no
    sentence cut is cut at the middle of its latest non-speech stretch of at least 200 ms.
    Each partial is published as `PartialTranscript`
    with the fixed sentences and the live words after them, its raw text, tokens and lexicon
    corrections. `transcript()` returns the lexicon-corrected `FinalTranscript` of the utterance
    so far: the fixed sentences joined with a batch pass over the audio after the latest cut.
    `flush()` closes the utterance and publishes that same composition. Implements
    `SpeechInputPort`.

    Every block that passes the half-duplex gate while nothing plays and no admitted utterance
    is open feeds the `ForegroundGate`'s noise floor. With `foreground_gate` on, an utterance
    opened by a speech start waits on the gate: its `SpeechStarted` and its latest partial are
    held until the first segment's stop edge or `foreground_decide_ms` of speech, whichever
    comes first, when the gate judges the segment's audio. A foreground segment publishes the
    held events, then the segment's stop and `SpeechSegment` when it has ended, and the
    utterance continues as above. A background segment abandons the utterance before the bus
    hears of it. A name hit reopens an utterance when the gate admits the hit's sentence; the
    first speech start after a hit that arrived mid-speech begins its segment at the end of the
    segment the hit published.
    """

    def __init__(
        self,
        config: AudioConfig,
        listen: ListenConfig,
        models_dir: Path,
        bus: EventBus,
        lexicon: LexiconMatcher,
        names: LexiconMatcher,
        playing: Callable[[], bool],
        user_muted: Callable[[], bool],
        stream_factory: Callable[..., Any] = sounddevice.InputStream,
    ):
        self._config = config
        self._foreground = ForegroundGate(config)
        self._decide_s = config.foreground_decide_ms / 1000
        self._barge_s = config.barge_in_ms / 1000
        self._barging = False
        self._bursts: list[list[float | None]] = []
        self._pending = False
        self._transcribing = False
        self._held: SpeechStarted | None = None
        self._held_partial: tuple[str, list[Word], list[Token], float] | None = None
        self._bus = bus
        self._lexicon = lexicon
        self._playing = playing
        self._user_muted = user_muted
        self._muted = False
        self._echo_listening = False
        self._stats = GuardStats()
        self._was_playing = False
        self._segment_start_ts = 0.0
        self._mic = MicStream(config.input_device, self._on_block, stream_factory)
        self._vad = VadModel()
        self._hysteresis = VadHysteresis(config.vad_start, config.vad_stop)
        self._buffer = UtteranceBuffer(config.pre_roll_ms, listen.wake_window_s)
        self._settled_text = ""
        self._settled_count = 0
        self._settled_corrections: list[Correction] = []
        self._silences = SilenceLog()
        self._fixer = SentenceFixer()
        self._fixing: tuple[Future[FinalTranscript], float] | None = None
        self._transcriber = StreamingTranscriber(
            models_dir / PARAKEET_DIR,
            config.stt_chunk_s,
            config.stt_context,
            window_s=config.final_window_s,
            overlap_s=config.final_overlap_s,
        )
        self._search = MutedNameSearch(
            config,
            listen,
            bus,
            self._buffer,
            self._transcriber,
            self._vad,
            self._hysteresis,
            names,
            self._foreground,
        )

    async def load(self):
        """Loads Parakeet on the `stt` thread; the VAD model loads with the instance."""
        self._loop = asyncio.get_running_loop()
        await asyncio.to_thread(self._transcriber.start, self._on_partial)

    def open(self):
        """Opens the microphone."""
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
        """Resets the wake path as the owner's gate moves to `muted`.

        Closing the gate drops an open utterance and returns the VAD edges to silence; opening
        it leaves the audio already retained by a name hit in place.
        """
        if muted:
            self.abandon()
            return
        self._search.reset()
        self._hysteresis.reset()
        self._reset_partial_correction()
        self._silences.clear()

    def set_transcribing(self, on: bool):
        """Takes every utterance on the ordinary path while `on` holds, the gate's state aside.

        Transcription admits every voice, so the foreground gate holds no utterance back.
        """
        self._transcribing = on

    def name_admitted(self, hit: NameHit) -> bool:
        """Returns whether the sentence carrying `hit` stands above the room as foreground."""
        span = self._buffer.between(hit.sentence_start_ts, hit.end_ts)
        return self._foreground.admits(span, "name")

    def set_echo_listening(self, active: bool):
        """Marks playback guarded by echo cancellation while `active` is true.

        Activating drops an open utterance and clears the VAD's recurrent state; while it holds,
        one frame above the VAD stop threshold starts a candidate, and `barge_in_ms` of speech
        within `BARGE_WINDOW_S` that passes the foreground gate publishes `VoiceBargeIn`.
        """
        if active != self._echo_listening:
            logger.info(
                "Echo listening {} t={:.3f} playing={} utterance_open={}",
                "on" if active else "off",
                time.time(),
                self._playing(),
                self._buffer.utterance_id is not None,
            )
            if not active:
                logger.info("Echo guard summary: {}", self._stats.summary())
            self._stats = GuardStats()
        self._echo_listening = active
        self._hysteresis.start_frames = 1 if active else EDGE_FRAMES
        self._hysteresis.start_threshold = (
            self._config.vad_stop if active else self._config.vad_start
        )
        if active:
            self.abandon()
            self._vad.reset()

    def recent_audio(self, seconds: float) -> np.ndarray:
        """Returns the last `seconds` of the current utterance as 16 kHz float32 samples."""
        return self._buffer.audio(seconds)

    async def transcript(self) -> FinalTranscript:
        """Returns the corrected transcript of the open utterance so far, which stays open.

        The fixed sentences join a batch pass over the audio after the latest cut, and the
        joined transcript passes through `LexiconMatcher.correct` on the event loop.
        """
        return self._lexicon.correct(await self._composed(*self._passes()))

    async def flush(self) -> FinalTranscript:
        """Closes the current utterance, publishes its corrected transcript and returns it.

        The transcript is the composition `transcript()` returns; the utterance closes when the
        call is made, and queued partial jobs are dropped.
        """
        passes = self._passes()
        self._reset_utterance()
        final = self._lexicon.correct(await self._composed(*passes))
        self._bus.publish(final)
        return final

    def close(self, final: FinalTranscript):
        """Closes the current utterance on `final`, a transcript `transcript()` returned.

        `final` is published, and queued partial jobs are dropped.
        """
        self._reset_utterance()
        self._bus.publish(final)

    def _reset_utterance(self):
        self._transcriber.abandon()
        self._buffer.clear()
        self._silences.clear()
        self._reset_sentences()
        self._reset_partial_correction()
        self._hysteresis.reset()

    def abandon(self):
        """Drops the current utterance and any wake segment in progress."""
        self._transcriber.abandon()
        self._buffer.clear()
        self._reset_sentences()
        self._reset_partial_correction()
        self._hysteresis.reset()
        self._search.reset()
        self._silences.clear()
        self._pending = False
        self._held = None
        self._held_partial = None
        self._barging = False
        self._bursts = []

    def _on_block(self, block: np.ndarray, ts: float):
        self._loop.call_soon_threadsafe(self._process, block, ts)

    def _on_partial(
        self, text: str, words: list[Word], tokens: list[Token], audio_end_ts: float
    ):
        self._loop.call_soon_threadsafe(
            self._publish_partial, text, words, tokens, audio_end_ts
        )

    def _process(self, block: np.ndarray, ts: float):
        rms = float(np.sqrt(np.mean(np.square(block))))
        playing = self._playing()
        if self._was_playing and not playing and self._stats.playing_unguarded:
            logger.info(
                "Playback ended with echo listening off: playing_unguarded={}",
                self._stats.playing_unguarded,
            )
            self._stats = GuardStats()
        self._was_playing = playing
        unguarded = playing and not self._echo_listening
        if self._muted or unguarded:
            if self._muted:
                self._stats.muted += 1
            else:
                self._stats.playing_unguarded += 1
            if self._buffer.utterance_id is not None:
                self.abandon()
            self._bus.publish(VadFrame(ts=ts, prob=0.0, rms=rms, muted=True))
            return
        if not self._playing() and (self._buffer.utterance_id is None or self._pending):
            self._foreground.hear(rms)
        if self._user_muted() and not self._transcribing and self._buffer.utterance_id is None:
            self._stats.user_muted += 1
            self._search.feed(block, ts, rms)
            return
        self._buffer.push(block, ts)
        prob = self._vad.probability(block)
        self._bus.publish(VadFrame(ts=ts, prob=prob, rms=rms, muted=False))
        edge = self._hysteresis.update(prob, ts)
        self._stats.max_prob = max(self._stats.max_prob, prob)
        if edge == "start":
            self._stats.start_edges += 1
            if self._buffer.utterance_id is not None and not self._barging:
                self._stats.ignored_starts += 1
        self._track_silence(edge)
        if self._barging and edge is not None and self._buffer.utterance_id is not None:
            self._track_burst(edge)
            edge = None
        if edge == "start" and self._buffer.utterance_id is None:
            edge_ts_now = self._hysteresis.edge_ts
            self._buffer.begin(new_id("U"))
            self._reset_sentences()
            self._reset_partial_correction()
            self._silences.clear()
            self._transcriber.begin(self._buffer.utterance_id, self._buffer.start_ts)
            self._transcriber.feed(self._buffer.audio())
            self._pending = self._config.foreground_gate and not self._transcribing
            self._barging = self._echo_listening
            self._bursts = [[edge_ts_now, None]]
            if self._barging:
                self._stats.candidates += 1
        elif self._buffer.utterance_id is not None:
            self._transcriber.feed(block)
        utterance_id = self._buffer.utterance_id
        edge_ts = self._hysteresis.edge_ts
        if edge == "start":
            resume_ts, self._search.resume_ts = self._search.resume_ts, None
            self._segment_start_ts = edge_ts if resume_ts is None else resume_ts
            started = SpeechStarted(ts=ts, utterance_id=utterance_id, onset_ts=edge_ts)
            if self._pending:
                self._held = started
            else:
                self._bus.publish(started)
        elif edge == "stop":
            self._transcriber.drain()
            ended = [
                SpeechStopped(ts=ts, utterance_id=utterance_id, offset_ts=edge_ts),
                SpeechSegment(
                    ts=ts,
                    utterance_id=utterance_id,
                    segment_id=new_id("SG"),
                    start_ts=self._segment_start_ts,
                    end_ts=edge_ts,
                    samples=self._buffer.between(self._segment_start_ts, edge_ts),
                ),
            ]
            if self._pending:
                self._decide(edge_ts, ended)
            else:
                for event in ended:
                    self._bus.publish(event)
        elif self._barging:
            end_ts = ts + len(block) / SAMPLE_RATE
            onset = self._barge_onset(end_ts)
            if onset is not None:
                self._segment_start_ts = onset
                self._barge(end_ts)
            elif not self._hysteresis.speaking and end_ts - self._last_voiced_ts() > BARGE_WINDOW_S:
                self._stats.abandoned += 1
                self.abandon()
        elif self._pending:
            end_ts = ts + len(block) / SAMPLE_RATE
            if end_ts - self._segment_start_ts >= self._decide_s:
                self._decide(end_ts, [])

    def _track_burst(self, edge: str):
        """Records a speech start or stop edge of a barge-in candidate."""
        if edge == "start":
            self._bursts.append([self._hysteresis.edge_ts, None])
        else:
            self._bursts[-1][1] = self._hysteresis.edge_ts

    def _last_voiced_ts(self) -> float:
        """Returns the end of the candidate's latest speech burst."""
        return self._bursts[-1][1]

    def _barge_onset(self, end_ts: float) -> float | None:
        """Returns the first window burst's start once the window holds `barge_in_ms` of speech.

        Voiced time counts only while speech is open, so a fire always precedes the segment's
        stop edge.
        """
        floor = end_ts - BARGE_WINDOW_S
        self._bursts = [b for b in self._bursts[:-1] if b[1] > floor] + self._bursts[-1:]
        if not self._hysteresis.speaking:
            return None
        voiced = sum(max(0.0, (b[1] or end_ts) - max(b[0], floor)) for b in self._bursts)
        return self._bursts[0][0] if voiced >= self._barge_s else None

    def _barge(self, end_ts: float):
        """Publishes `VoiceBargeIn` when the gate admits the speech heard over playback."""
        self._barging = False
        samples = self._buffer.between(self._segment_start_ts, end_ts)
        if self._config.foreground_gate and not self._foreground.admits(samples, "speech"):
            self.abandon()
            return
        utterance_id = self._buffer.utterance_id
        self._bus.publish(
            VoiceBargeIn(ts=time.time(), utterance_id=utterance_id, onset_ts=self._segment_start_ts)
        )
        if self._pending:
            self._admit([])

    def _decide(self, end_ts: float, ended: list[SpeechStopped | SpeechSegment]):
        """Publishes the held utterance when the gate admits its segment, else abandons it."""
        samples = self._buffer.between(self._segment_start_ts, end_ts)
        if not self._foreground.admits(samples, "speech"):
            self.abandon()
            return
        self._admit(ended)

    def _admit(self, ended: list[SpeechStopped | SpeechSegment]):
        """Publishes the held utterance's events and its latest partial."""
        held, partial = self._held, self._held_partial
        self._pending = False
        self._held = None
        self._held_partial = None
        for event in [held, *ended]:
            self._bus.publish(event)
        if partial is not None:
            self._publish_partial(*partial)

    def _publish_partial(
        self, text: str, words: list[Word], tokens: list[Token], audio_end_ts: float
    ):
        if self._buffer.utterance_id is None:
            if self._user_muted():
                self._search.hear(tokens)
            return
        if self._pending:
            self._held_partial = (text, words, tokens, audio_end_ts)
            return
        utterance_id = self._buffer.utterance_id
        raw_text, running_words, running_tokens = self._fixer.running(text, words, tokens)
        corrected, corrections = self._correct_partial(running_words)
        self._bus.publish(
            PartialTranscript(
                ts=time.time(),
                utterance_id=utterance_id,
                text=corrected,
                words=running_words,
                tokens=running_tokens,
                raw_text=raw_text,
                corrections=corrections,
                audio_end_ts=audio_end_ts,
            )
        )
        if self._fixing is None:
            age = audio_end_ts - self._stream_start()
            cut_ts = self._fixer.cut(words) if age <= self._transcriber.timed_s else None
            if cut_ts is None and age >= self._transcriber.timed_s - NEAR_TIMED_S:
                cut_ts = self._fixer.silence_cut(
                    self._silences_between(self._stream_start(), self._audio_end()),
                    self._stream_start(),
                )
            if cut_ts is not None:
                self._cut(utterance_id, cut_ts)

    def _stream_start(self) -> float:
        """Returns the time of the first sample after the latest cut, or the utterance start."""
        if self._fixing is not None:
            return self._fixing[1]
        end_ts = self._fixer.end_ts
        return self._buffer.start_ts if end_ts is None else end_ts

    def _audio_end(self) -> float:
        """Returns the time just after the open utterance's last sample."""
        return self._buffer.start_ts + len(self._buffer.audio()) / SAMPLE_RATE

    def _cut(self, utterance_id: str, cut_ts: float):
        """Queues the batch pass on the sentence that ends at `cut_ts` and streams from the cut."""
        start_ts = self._stream_start()
        future = self._transcriber.final(
            self._buffer.between(start_ts, cut_ts),
            start_ts,
            self._silences_between(start_ts, cut_ts),
        )
        self._fixing = (future, cut_ts)
        future.add_done_callback(
            lambda done: self._loop.call_soon_threadsafe(self._fixed, done)
        )
        self._transcriber.begin(utterance_id, cut_ts)
        self._transcriber.feed(self._buffer.between(cut_ts, self._audio_end()))
        logger.debug("Sentence cut at {:.2f} s", cut_ts - self._buffer.start_ts)

    def _fixed(self, future: Future[FinalTranscript]):
        """Keeps the sentence pass of the cut in flight as fixed when `future` is that pass."""
        if self._fixing is None or self._fixing[0] is not future:
            return
        self._fixing = None
        if future.exception() is not None:
            logger.warning("sentence transcription failed: {}", future.exception())
            return
        self._fixer.fix(future.result())
        self._reset_partial_correction()

    def _passes(
        self,
    ) -> tuple[list[FinalTranscript], Future[FinalTranscript] | None, Future[FinalTranscript]]:
        """Queues the pass after the latest cut; returns it with the fixed and in-flight passes."""
        start_ts = self._stream_start()
        end_ts = self._audio_end()
        remainder = self._transcriber.final(
            self._buffer.between(start_ts, end_ts),
            start_ts,
            self._silences_between(start_ts, end_ts),
        )
        in_flight = None if self._fixing is None else self._fixing[0]
        return list(self._fixer.sentences), in_flight, remainder

    async def _composed(
        self,
        sentences: list[FinalTranscript],
        in_flight: Future[FinalTranscript] | None,
        remainder: Future[FinalTranscript],
    ) -> FinalTranscript:
        """Returns the fixed sentences, the in-flight sentence and the remainder joined."""
        if in_flight is not None:
            sentences = [*sentences, await asyncio.wrap_future(in_flight)]
        return SentenceFixer.join([*sentences, await asyncio.wrap_future(remainder)])

    def _silences_between(self, start_ts: float, end_ts: float) -> list[tuple[float, float]]:
        """Returns the non-speech stretches inside `start_ts`..`end_ts`, the open one included."""
        stretches = list(self._silences.stretches)
        if self._silences.start is not None and end_ts - self._silences.start >= MIN_SILENCE_S:
            stretches.append((self._silences.start, end_ts))
        return [
            (max(start, start_ts), min(end, end_ts))
            for start, end in stretches
            if end > start_ts and start < end_ts
        ]

    def _reset_sentences(self):
        """Drops the fixed sentences and the sentence pass in flight."""
        self._fixer.clear()
        self._fixing = None

    def _track_silence(self, edge: str | None):
        """Records the non-speech stretch between a stop edge and the next start edge."""
        if edge == "stop":
            self._silences.start = self._hysteresis.edge_ts
        elif edge == "start":
            self._silences.close(self._hysteresis.edge_ts)

    def _reset_partial_correction(self):
        """Clears the settled prefix of the utterance's partial correction."""
        self._settled_text = ""
        self._settled_count = 0
        self._settled_corrections = []

    def _correct_partial(self, words: list[Word]) -> tuple[str, list[Correction]]:
        """Corrects the last `partial_tail_words` words and joins them to the settled prefix.

        The settled prefix grows up to the tail's first word and ends before any correction
        that spans that word, so a multi-word term is corrected whole.
        """
        tail_start = max(0, len(words) - self._config.partial_tail_words)
        if tail_start < self._settled_count:
            self._reset_partial_correction()
        if tail_start > self._settled_count:
            cut = self._settle_cut(words, tail_start)
            if cut > self._settled_count:
                added, added_corrections = self._lexicon.correct_words(
                    words[self._settled_count : cut]
                )
                offset = len(self._settled_text) + 1 if self._settled_text else 0
                self._settled_text = (
                    added if not self._settled_text else f"{self._settled_text} {added}"
                )
                self._settled_corrections.extend(
                    correction.model_copy(
                        update={
                            "start": correction.start + offset,
                            "end": correction.end + offset,
                        }
                    )
                    for correction in added_corrections
                )
                self._settled_count = cut
        corrected, corrections = self._lexicon.correct_words(words[self._settled_count :])
        offset = len(self._settled_text) + 1 if self._settled_text else 0
        text = corrected if not self._settled_text else f"{self._settled_text} {corrected}"
        return text, [
            *self._settled_corrections,
            *(
                correction.model_copy(
                    update={"start": correction.start + offset, "end": correction.end + offset}
                )
                for correction in corrections
            ),
        ]

    def _settle_cut(self, words: list[Word], tail_start: int) -> int:
        """Returns `tail_start`, or the first word of the correction that spans that word."""
        _, pending = self._lexicon.correct_words(words[self._settled_count :])
        boundary = words[tail_start].start_ts
        for correction in pending:
            if correction.start_ts < boundary <= correction.end_ts:
                return next(
                    (
                        index
                        for index in range(tail_start - 1, self._settled_count - 1, -1)
                        if words[index].start_ts == correction.start_ts
                    ),
                    self._settled_count,
                )
        return tail_start
