import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import sounddevice

from jarvis.audio.foreground_gate import ForegroundGate, OwnerMatch
from jarvis.audio.mic_stream import SAMPLE_RATE, MicStream
from jarvis.audio.muted_name_search import MutedNameSearch
from jarvis.audio.streaming_transcriber import MIN_SILENCE_S, StreamingTranscriber
from jarvis.audio.utterance_buffer import UtteranceBuffer
from jarvis.audio.vad_hysteresis import VadHysteresis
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
from jarvis.contracts.records.correction import Correction
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word
from jarvis.ids import new_id
from jarvis.lexicon.lexicon_matcher import LexiconMatcher

PARAKEET_DIR = "parakeet-tdt-0.6b-v3"


class SpeechInput:
    """Microphone capture, voice activity, utterance segmentation and speech-to-text.

    Half-duplex gating comes first: while `set_muted(True)` holds, or while `playing()` returns
    true with `voice_barge_in` and echo listening off, the block is dropped and published as a
    muted `VadFrame`, and an utterance open at that moment is abandoned. While `user_muted()`
    returns true or echo listening is on, with no utterance open, the block goes to
    `MutedNameSearch`, which keeps it in the retained window and searches it for the owner's
    name, corrected by the `names` matcher; the bus sees `VadFrame`s alone until a hit reopens
    one utterance and publishes `NameHeard`. `set_echo_listening(active)` runs that search while
    Jarvis speaks, with `active` lifting the comma rule: activating drops an open utterance and
    deactivating restores the rule, leaving an utterance reopened by a name hit in place. Every
    other block is scored by Silero VAD on
    the event loop and published as `VadFrame`. A speech start opens an utterance with the
    pre-roll and publishes `SpeechStarted`; a speech stop publishes `SpeechStopped`, then the
    `SpeechSegment` from the latest start's onset to the stop's offset with its audio, and leaves
    the utterance open, so resumed speech continues the same utterance. Non-speech stretches of
    at least 200 ms are kept with the utterance and travel with its audio to the final pass. The
    open utterance streams to Parakeet, and each partial is published as `PartialTranscript` with
    its raw text, tokens and lexicon corrections. `flush()` closes the utterance and publishes
    its lexicon-corrected `FinalTranscript`. Implements `SpeechInputPort`.

    Every block that passes the half-duplex gate while nothing plays and no admitted utterance
    is open feeds the `ForegroundGate`'s noise floor. With `foreground_gate` on, an utterance
    opened by a speech start waits on the gate: its `SpeechStarted` and its latest partial are
    held until the first segment's stop edge or `foreground_decide_ms` of speech, whichever
    comes first, when the gate judges the segment's audio. A foreground segment publishes the
    held events, then the segment's stop and `SpeechSegment` when it has ended, and the
    utterance continues as above. A background segment abandons the utterance before the bus
    hears of it. A name hit reopens an utterance when the gate admits the hit's sentence.
    `owner_match` scores audio against the owner's voice for the gate.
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
        owner_match: OwnerMatch | None = None,
    ):
        self._config = config
        self._foreground = ForegroundGate(config, owner_match)
        self._decide_s = config.foreground_decide_ms / 1000
        self._pending = False
        self._held: SpeechStarted | None = None
        self._held_partial: tuple[str, list[Word], list[Token], float] | None = None
        self._bus = bus
        self._lexicon = lexicon
        self._playing = playing
        self._user_muted = user_muted
        self._muted = False
        self._echo_listening = False
        self._segment_start_ts = 0.0
        self._mic = MicStream(config.input_device, self._on_block, stream_factory)
        self._vad = VadModel()
        self._hysteresis = VadHysteresis(config.vad_start, config.vad_stop)
        self._buffer = UtteranceBuffer(config.pre_roll_ms, listen.wake_window_s)
        self._settled_text = ""
        self._settled_count = 0
        self._settled_corrections: list[Correction] = []
        self._silences: list[tuple[float, float]] = []
        self._silence_start: float | None = None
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
        self._clear_silences()

    def set_echo_listening(self, active: bool):
        """Routes blocks to the name search, with the name alone waking, while `active` is true.

        Activating drops an open utterance and clears the search, with the comma rule lifted;
        deactivating restores the comma rule and clears a search with no utterance open,
        leaving an utterance reopened by a name hit in place.
        """
        self._echo_listening = active
        if active:
            self.abandon()
            self._search.set_vocative_only(False)
            return
        self._search.set_vocative_only(True)
        if self._buffer.utterance_id is None:
            self._search.reset()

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
        audio = self._buffer.audio()
        silences = self._silences_to(self._buffer.start_ts + len(audio) / SAMPLE_RATE)
        future = self._transcriber.finish(audio, silences)
        self._buffer.clear()
        self._clear_silences()
        self._reset_partial_correction()
        self._hysteresis.reset()
        final = self._lexicon.correct(await asyncio.wrap_future(future))
        self._bus.publish(final)
        return final

    def abandon(self):
        """Drops the current utterance and any wake segment in progress."""
        self._transcriber.abandon()
        self._buffer.clear()
        self._reset_partial_correction()
        self._hysteresis.reset()
        self._search.reset()
        self._clear_silences()
        self._pending = False
        self._held = None
        self._held_partial = None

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
        if self._muted or (
            self._playing() and not (self._config.voice_barge_in or self._echo_listening)
        ):
            if self._buffer.utterance_id is not None:
                self.abandon()
            self._bus.publish(VadFrame(ts=ts, prob=0.0, rms=rms, muted=True))
            return
        if not self._playing() and (self._buffer.utterance_id is None or self._pending):
            self._foreground.hear(rms)
        if (self._user_muted() or self._echo_listening) and self._buffer.utterance_id is None:
            self._search.feed(block, ts, rms)
            return
        self._buffer.push(block, ts)
        prob = self._vad.probability(block)
        self._bus.publish(VadFrame(ts=ts, prob=prob, rms=rms, muted=False))
        edge = self._hysteresis.update(prob, ts)
        self._track_silence(edge)
        if edge == "start" and self._buffer.utterance_id is None:
            self._buffer.begin(new_id("U"))
            self._reset_partial_correction()
            self._clear_silences()
            self._transcriber.begin(self._buffer.utterance_id, self._buffer.start_ts)
            self._transcriber.feed(self._buffer.audio())
            self._pending = self._config.foreground_gate
        elif self._buffer.utterance_id is not None:
            self._transcriber.feed(block)
        utterance_id = self._buffer.utterance_id
        edge_ts = self._hysteresis.edge_ts
        if edge == "start":
            self._segment_start_ts = edge_ts
            started = SpeechStarted(ts=ts, utterance_id=utterance_id, onset_ts=edge_ts)
            if self._pending:
                self._held = started
            else:
                self._bus.publish(started)
        elif edge == "stop":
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
        elif self._pending:
            end_ts = ts + len(block) / SAMPLE_RATE
            if end_ts - self._segment_start_ts >= self._decide_s:
                self._decide(end_ts, [])

    def _decide(self, end_ts: float, ended: list[SpeechStopped | SpeechSegment]):
        """Publishes the held utterance when the gate admits its segment, else abandons it."""
        samples = self._buffer.between(self._segment_start_ts, end_ts)
        if not self._foreground.admits(samples, "speech"):
            self.abandon()
            return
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
            if self._user_muted() or self._echo_listening:
                self._search.hear(tokens)
            return
        if self._pending:
            self._held_partial = (text, words, tokens, audio_end_ts)
            return
        corrected, corrections = self._correct_partial(words)
        self._bus.publish(
            PartialTranscript(
                ts=time.time(),
                utterance_id=self._buffer.utterance_id,
                text=corrected,
                words=words,
                tokens=tokens,
                raw_text=text,
                corrections=corrections,
                audio_end_ts=audio_end_ts,
            )
        )

    def _track_silence(self, edge: str | None):
        """Records the non-speech stretch between a stop edge and the next start edge."""
        if edge == "stop":
            self._silence_start = self._hysteresis.edge_ts
        elif edge == "start" and self._silence_start is not None:
            self._record_silence(self._hysteresis.edge_ts)

    def _record_silence(self, end_ts: float):
        """Appends the open stretch when it lasts at least `MIN_SILENCE_S`."""
        start_ts = self._silence_start
        self._silence_start = None
        if start_ts is not None and end_ts - start_ts >= MIN_SILENCE_S:
            self._silences.append((start_ts, end_ts))

    def _silences_to(self, end_ts: float) -> list[tuple[float, float]]:
        """Returns the utterance's silences, closing an open stretch at `end_ts`."""
        if self._silence_start is not None:
            self._record_silence(end_ts)
        return list(self._silences)

    def _clear_silences(self):
        """Drops the utterance's silences and any open stretch."""
        self._silences.clear()
        self._silence_start = None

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
