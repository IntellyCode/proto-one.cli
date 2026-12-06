import asyncio
import threading
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import sounddevice as sd
from loguru import logger

from jarvis.audio import SpeechInput, speech_input, streaming_transcriber
from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Correction,
    Event,
    FinalTranscript,
    PartialTranscript,
    SpeechAbandoned,
    SpeechSegment,
    SpeechStarted,
    SpeechStopped,
    VadFrame,
    VoiceBargeIn,
    Word,
)

BLOCK_S = BLOCK_SIZE / SAMPLE_RATE


def tone(amplitude: float) -> np.ndarray:
    t = np.arange(BLOCK_SIZE) / SAMPLE_RATE
    return (amplitude * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)


SILENCE = np.zeros(BLOCK_SIZE, dtype=np.float32)


class FakeMic:
    """`MicStream` whose `on_block` the test calls directly; `last` is the latest instance."""

    def __init__(self, device: str | int | None, on_block, stream_factory):
        self.on_block = on_block
        FakeMic.last = self

    def start(self):
        """Does nothing."""

    def stop(self):
        """Does nothing."""


class FakeVad:
    """`VadModel` whose probability is the peak amplitude of the block."""

    def probability(self, block: np.ndarray) -> float:
        """Returns the peak absolute sample of `block`."""
        return float(np.abs(block).max())

    resets = 0

    def reset(self):
        """Counts the reset."""
        FakeVad.resets += 1


class FakeTranscriber:
    """`StreamingTranscriber` that records its calls; `last` is the latest instance."""

    def __init__(
        self,
        model_dir: Path,
        chunk_s: float,
        context: tuple[int, int],
        window_s: float = 30.0,
        overlap_s: float = 2.0,
    ):
        self.model_dir = model_dir
        self.began: list[tuple[str, float]] = []
        self.fed: list[np.ndarray] = []
        self.abandoned = 0
        self.drained = 0
        self.texts: list[str] = []
        self.finals: list[tuple[float, int, list[tuple[float, float]]]] = []
        FakeTranscriber.last = self

    def start(self, on_partial):
        """Keeps `on_partial` for the test to call."""
        self.on_partial = on_partial

    def begin(self, utterance_id: str, start_ts: float):
        """Records the utterance start."""
        self.began.append((utterance_id, start_ts))

    def feed(self, audio: np.ndarray):
        """Records the fed audio."""
        self.fed.append(audio)

    def drain(self):
        """Counts the call."""
        self.drained += 1

    timed_s = 20.48

    def final(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: tuple[tuple[float, float], ...] = (),
    ) -> Future[FinalTranscript]:
        """Records the pass and returns a resolved future holding the next of `texts`.

        The text is "hello" once `texts` runs out; the transcript holds one word over `audio`.
        """
        utterance_id = self.began[-1][0]
        text = self.texts.pop(0) if self.texts else "hello"
        self.finals.append((start_ts, len(audio), list(silences)))
        end_ts = start_ts + len(audio) / SAMPLE_RATE
        future: Future[FinalTranscript] = Future()
        future.set_result(
            FinalTranscript(
                ts=0.0,
                utterance_id=utterance_id,
                text=text,
                raw_text=text,
                words=[Word(text=text, start_ts=start_ts, end_ts=end_ts)] if text else [],
                tokens=[],
                corrections=[],
                t_start=start_ts,
                t_end=end_ts,
                mean_confidence=None,
            )
        )
        return future

    def abandon(self):
        """Counts the call."""
        self.abandoned += 1

    def stop(self):
        """Does nothing."""


class FakeMatcher:
    """`LexiconMatcher` that spells "hello" as "Hello" and records the words and finals."""

    def __init__(self):
        self.received: list[FinalTranscript] = []
        self.words: list[list[Word]] = []

    def correct_words(self, words: list[Word]) -> tuple[str, list[Correction]]:
        """Records `words` and returns them as "Hello" with its correction."""
        self.words.append(words)
        return "Hello", [_hello()]

    def correct(self, final: FinalTranscript) -> FinalTranscript:
        """Records `final` and returns it with "hello" corrected to "Hello"."""
        self.received.append(final)
        return final.model_copy(update={"text": "Hello", "corrections": [_hello()]})


def _hello() -> Correction:
    return Correction(
        raw_span="hello",
        term="Hello",
        term_id="L-1",
        alias_id=None,
        method="fuzzy",
        cost=0.1,
        start_ts=100.0,
        end_ts=100.3,
        start=0,
        end=5,
    )


class Playback:
    """The `playing` callable of `SpeechInput`; `on` says whether a lane plays."""

    def __init__(self):
        self.on = False

    def playing(self) -> bool:
        """Returns `on`."""
        return self.on


class Gate:
    """The owner's listening mute, as `SpeechInput` reads it."""

    def __init__(self):
        self.muted = False


def mute(speech: SpeechInput, gate: Gate, muted: bool):
    """Moves the owner's gate and applies its reset, as `Listening` does."""
    gate.muted = muted
    speech.set_user_muted(muted)


@pytest.fixture
def playback() -> Playback:
    return Playback()


@pytest.fixture
def gate() -> Gate:
    return Gate()


@pytest.fixture
def matcher() -> FakeMatcher:
    return FakeMatcher()


@pytest.fixture
def config() -> JarvisConfig:
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    config.audio = config.audio.model_copy(
        update={"echo_cancel": False, "foreground_margin_db": -1000.0, "min_speech_dbfs": -1000.0}
    )
    return config


@pytest.fixture
def turn():
    return SimpleNamespace(text_only=False)


@pytest.fixture
async def setup(monkeypatch, config, matcher, playback, gate, turn):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    speech = SpeechInput(
        config.audio,
        config.listen,
        Path("models"),
        bus,
        matcher,
        matcher,
        playback.playing,
        lambda: gate.muted,
        lambda text: True,
        turn_text_only=lambda: turn.text_only,
    )
    await speech.load()
    speech.open()
    yield speech, events
    await speech.stop()


class FakeDump:
    """`UtteranceDump` that keeps every write as an (audio, meta) pair."""

    def __init__(self):
        self.writes: list[tuple[np.ndarray, dict]] = []

    def write(self, audio: np.ndarray, meta: dict):
        """Keeps the written audio and metadata."""
        self.writes.append((audio, meta))


@pytest.fixture
async def dumped(monkeypatch, config, matcher, playback, gate):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    dump = FakeDump()
    speech = SpeechInput(
        config.audio,
        config.listen,
        Path("models"),
        bus,
        matcher,
        matcher,
        playback.playing,
        lambda: gate.muted,
        lambda text: True,
        dump=dump,
    )
    await speech.load()
    speech.open()
    yield speech, dump, events
    await speech.stop()


class Recorder:
    """Collects every event published on the bus."""

    def __init__(self, bus: EventBus):
        self._bus = bus
        self._subscription = bus.subscribe(Event)

    async def drain(self) -> list[Event]:
        """Returns the events published since the previous drain."""
        subscription, self._subscription = self._subscription, self._bus.subscribe(Event)
        subscription.close()
        return [e async for e in subscription]


class Feeder:
    """Delivers blocks through the fake microphone, 32 ms apart from ts 100.0."""

    def __init__(self):
        self.n = 0

    async def __call__(self, *blocks: np.ndarray):
        """Delivers `blocks` and lets the loop process them."""
        for block in blocks:
            FakeMic.last.on_block(block, 100.0 + self.n * BLOCK_S)
            self.n += 1
        await asyncio.sleep(0)


def edges(queued: list[Event]) -> list[Event]:
    return [e for e in queued if isinstance(e, SpeechStarted | SpeechStopped)]


async def test_utterance_opens_with_pre_roll_and_streams_every_block(setup):
    speech, _ = setup
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9))
    transcriber = FakeTranscriber.last
    [(_, start_ts)] = transcriber.began
    assert start_ts == pytest.approx(100.0 + 22 * BLOCK_S - 0.3)
    assert [len(audio) for audio in transcriber.fed] == [4800, BLOCK_SIZE]
    assert len(speech.recent_audio(8.0)) == 4800 + BLOCK_SIZE


async def test_speech_stop_publishes_the_segment_from_onset_to_offset(setup):
    speech, events = setup
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE, SILENCE)
    queued = await events.drain()
    [stopped] = [e for e in queued if isinstance(e, SpeechStopped)]
    [segment] = [e for e in queued if isinstance(e, SpeechSegment)]
    assert segment.utterance_id == stopped.utterance_id
    assert segment.segment_id.startswith("SG-")
    assert segment.start_ts == pytest.approx(100.0 + 20 * BLOCK_S)
    assert segment.end_ts == stopped.offset_ts == pytest.approx(100.0 + 23 * BLOCK_S)
    np.testing.assert_allclose(segment.samples, np.concatenate([tone(0.9)] * 3))


async def test_speech_stop_drains_the_stream_tail_once(setup):
    speech, events = setup
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE)
    transcriber = FakeTranscriber.last
    assert transcriber.drained == 0
    await feed(SILENCE, SILENCE)
    assert transcriber.drained == 1
    final = await speech.transcript()
    assert final.text == "Hello"
    assert transcriber.drained == 1


async def test_a_listening_stop_skips_the_drain_and_the_final_covers_the_tail(setup, turn):
    speech, _ = setup
    turn.text_only = True
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE)
    transcriber = FakeTranscriber.last
    await feed(SILENCE, SILENCE)
    assert transcriber.drained == 0
    final = await speech.transcript()
    assert final.text == "Hello"
    assert transcriber.finals[-1][1] == len(speech.recent_audio(60.0))


async def test_a_stop_keeps_the_drain_when_the_turn_needs_the_stop_text(setup, turn):
    _, _ = setup
    turn.text_only = False
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE, SILENCE)
    assert FakeTranscriber.last.drained == 1


async def test_a_user_muted_stop_keeps_the_drain(setup, turn, gate):
    _, _ = setup
    turn.text_only = True
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE)
    gate.muted = True
    await feed(SILENCE, SILENCE)
    assert FakeTranscriber.last.drained == 1


async def test_a_half_duplex_mute_keeps_the_drain(setup, turn):
    speech, _ = setup
    turn.text_only = True
    assert speech._drain_skipped()
    speech.set_muted(True)
    assert not speech._drain_skipped()


async def test_a_name_search_pending_keeps_the_drain(setup, turn, gate):
    _, _ = setup
    turn.text_only = True
    feed = Feeder()
    gate.muted = True
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE, SILENCE)
    gate.muted = False
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE, SILENCE)
    assert FakeTranscriber.last.drained == 1


async def test_a_barge_in_candidate_keeps_the_drain(monkeypatch, config, matcher):
    speech, _, _ = await _barging_speech(monkeypatch, config, matcher)
    speech._turn_text_only = lambda: True
    assert speech._drain_skipped()
    speech._barging = True
    assert not speech._drain_skipped()


async def test_flush_publishes_the_corrected_final_and_closes_the_utterance(setup, matcher):
    speech, events = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9), SILENCE, SILENCE)
    final = await speech.flush()
    [raw] = matcher.received
    assert (raw.text, raw.corrections) == ("hello", [])
    assert (final.text, final.raw_text) == ("Hello", "hello")
    assert [correction.term for correction in final.corrections] == ["Hello"]
    assert [e for e in await events.drain() if isinstance(e, FinalTranscript)] == [final]
    assert len(speech.recent_audio(8.0)) == 0
    await feed(tone(0.9), tone(0.9))
    first, second = FakeTranscriber.last.began
    assert first[0] == final.utterance_id
    assert second[0] != final.utterance_id


async def test_muted_blocks_skip_vad_and_publish_muted_frames(setup):
    speech, events = setup
    feed = Feeder()
    speech.set_muted(True)
    await feed(tone(0.9), tone(0.9), tone(0.9))
    queued = await events.drain()
    assert [(e.prob, e.muted) for e in queued] == [(0.0, True)] * 3
    assert FakeTranscriber.last.began == []
    assert len(speech.recent_audio(8.0)) == 0
    speech.set_muted(False)
    await feed(tone(0.9), tone(0.9))
    assert len(edges(await events.drain())) == 1


async def test_block_dropped_during_playback_abandons_the_open_utterance(setup, playback):
    speech, events = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9))
    playback.on = True
    await feed(tone(0.9), tone(0.9))
    queued = await events.drain()
    assert [(e.prob, e.muted) for e in queued if isinstance(e, VadFrame)][2:] == [(0.0, True)] * 2
    assert FakeTranscriber.last.abandoned == 1
    assert len(speech.recent_audio(8.0)) == 0
    playback.on = False
    await feed(tone(0.9), tone(0.9))
    [started] = edges(await events.drain())
    first, second = FakeTranscriber.last.began
    assert started.utterance_id == second[0] != first[0]


async def test_muting_abandons_the_open_utterance(setup):
    speech, _ = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9))
    speech.set_muted(True)
    await feed(tone(0.9))
    assert FakeTranscriber.last.abandoned == 1
    assert len(speech.recent_audio(8.0)) == 0


async def test_user_mute_routes_blocks_to_vad_and_unmute_listens_at_once(setup, gate):
    speech, events = setup
    feed = Feeder()
    mute(speech, gate, True)
    await feed(tone(0.9), tone(0.9), tone(0.9))
    queued = [e for e in await events.drain() if isinstance(e, VadFrame)]
    assert [(round(e.prob, 2), e.muted) for e in queued] == [(0.9, True)] * 3
    assert len(FakeTranscriber.last.began) == 1
    mute(speech, gate, False)
    await feed(tone(0.9), tone(0.9))
    assert len(edges(await events.drain())) == 1


async def test_half_duplex_mute_holds_after_user_unmute(setup, gate):
    speech, events = setup
    feed = Feeder()
    speech.set_muted(True)
    mute(speech, gate, True)
    mute(speech, gate, False)
    await feed(tone(0.9), tone(0.9))
    queued = [e for e in await events.drain() if isinstance(e, VadFrame)]
    assert [(e.prob, e.muted) for e in queued] == [(0.0, True)] * 2
    speech.set_muted(False)
    await feed(tone(0.9), tone(0.9))
    assert len(edges(await events.drain())) == 1


async def test_abandoning_an_utterance_publishes_speech_abandoned(setup):
    speech, events = setup
    await Feeder()(tone(0.9), tone(0.9))
    await events.drain()
    speech.abandon()
    assert [type(e) for e in await events.drain()] == [SpeechAbandoned]


async def test_echo_listening_activation_abandons_the_open_utterance(setup):
    speech, _ = setup
    feed = Feeder()
    await feed(tone(0.9), tone(0.9))
    assert len(speech.recent_audio(8.0)) > 0
    resets = FakeVad.resets
    speech.set_echo_listening(True)
    assert FakeTranscriber.last.abandoned == 1
    assert len(speech.recent_audio(8.0)) == 0
    assert FakeVad.resets == resets + 1


async def test_a_voice_over_playback_publishes_one_voice_barge_in(monkeypatch, config, matcher):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    audio = config.audio.model_copy(
        update={"foreground_margin_db": 10.0, "min_speech_dbfs": -55.0, "barge_in_ms": 100}
    )
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    playing = SimpleNamespace(on=False)
    speech = SpeechInput(
        audio,
        config.listen,
        Path("models"),
        bus,
        matcher,
        matcher,
        lambda: playing.on,
        lambda: False,
        lambda text: True,
    )
    await speech.load()
    speech.open()
    feed = Feeder()
    await feed(*[tone(0.05)] * 40)
    speech.set_echo_listening(True)
    playing.on = True
    await feed(*[tone(0.3)] * 20)
    quiet = await events.drain()
    assert [e for e in quiet if isinstance(e, VoiceBargeIn | SpeechStarted)] == []
    await feed(*[tone(0.9)] * 8)
    queued = await events.drain()
    barge_ins = [e for e in queued if isinstance(e, VoiceBargeIn)]
    assert len(barge_ins) == 1
    assert [e for e in queued if isinstance(e, SpeechStarted)]
    assert queued.index(barge_ins[0]) < queued.index(
        next(e for e in queued if isinstance(e, SpeechStarted))
    )
    await speech.stop()


async def _barging_speech(monkeypatch, config, matcher):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    audio = config.audio.model_copy(
        update={"foreground_margin_db": 10.0, "min_speech_dbfs": -55.0, "barge_in_ms": 300}
    )
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    playing = SimpleNamespace(on=False)
    speech = SpeechInput(
        audio, config.listen, Path("models"), bus, matcher, matcher, lambda: playing.on,
        lambda: False,
        lambda text: True,
    )
    await speech.load()
    speech.open()
    feed = Feeder()
    await feed(*[tone(0.05)] * 40)
    speech.set_echo_listening(True)
    playing.on = True
    await feed(*[tone(0.3)] * 30)
    await events.drain()
    return speech, events, feed


async def test_carved_bursts_add_up_to_one_voice_barge_in(monkeypatch, config, matcher):
    speech, events, feed = await _barging_speech(monkeypatch, config, matcher)
    burst, gap = [tone(0.9)] * 5, [SILENCE] * 3
    await feed(*burst, *gap, *burst)
    queued = await events.drain()
    assert len([e for e in queued if isinstance(e, VoiceBargeIn)]) == 1
    await speech.stop()


async def test_an_isolated_short_burst_publishes_no_voice_barge_in(monkeypatch, config, matcher):
    speech, events, feed = await _barging_speech(monkeypatch, config, matcher)
    await feed(*[tone(0.9)] * 6, *[SILENCE] * 40)
    queued = await events.drain()
    assert [e for e in queued if isinstance(e, VoiceBargeIn | SpeechStarted)] == []
    await speech.stop()


async def test_echo_listening_off_logs_the_guard_summary(monkeypatch, config, matcher):
    speech, events, feed = await _barging_speech(monkeypatch, config, matcher)
    await feed(*[tone(0.9)] * 6, *[SILENCE] * 40)
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}", level="DEBUG")
    try:
        speech.set_echo_listening(False)
    finally:
        logger.remove(sink)
    assert lines[0].startswith("Echo listening: state=off t=")
    assert lines[0].endswith("playing=True utterance_open=True\n")
    summary = lines[1]
    assert summary.startswith("Echo guard summary: muted=0 playing_unguarded=")
    assert "candidates=1 abandoned=0 max_prob=0.90" in summary
    await speech.stop()


async def test_echo_listening_set_again_logs_nothing(monkeypatch, config, matcher):
    speech, events, feed = await _barging_speech(monkeypatch, config, matcher)
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}", level="INFO")
    try:
        speech.set_echo_listening(True)
    finally:
        logger.remove(sink)
    assert lines == []
    await speech.stop()


async def test_a_voice_at_the_opening_of_a_playback_span_publishes_a_voice_barge_in(
    monkeypatch, config, matcher
):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    audio = config.audio.model_copy(
        update={"foreground_margin_db": 10.0, "min_speech_dbfs": -55.0, "barge_in_ms": 100}
    )
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    playing = SimpleNamespace(on=False)
    speech = SpeechInput(
        audio, config.listen, Path("models"), bus, matcher, matcher, lambda: playing.on,
        lambda: False,
        lambda text: True,
    )
    await speech.load()
    speech.open()
    feed = Feeder()
    await feed(*[tone(0.05)] * 40)
    speech.set_echo_listening(True)
    playing.on = True
    await feed(*[tone(0.9)] * 12)
    assert [e for e in await events.drain() if isinstance(e, VoiceBargeIn)]
    await speech.stop()


@pytest.fixture
async def gated(monkeypatch, config, matcher):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    audio = config.audio.model_copy(update={"foreground_margin_db": 10.0, "min_speech_dbfs": -55.0})
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    speech = SpeechInput(
        audio,
        config.listen,
        Path("models"),
        bus,
        matcher,
        matcher,
        lambda: False,
        lambda: False,
        lambda text: True,
    )
    await speech.load()
    speech.open()
    yield speech, events
    await speech.stop()



async def test_an_admitted_utterance_leaves_the_floor_at_the_room(gated):
    speech, events = gated
    feed = Feeder()
    await feed(*[tone(0.1)] * 100, *[tone(0.9)] * 300, SILENCE, SILENCE)
    await speech.flush()
    await events.drain()
    await feed(*[tone(0.1)] * 10, *[tone(0.9)] * 3, SILENCE, SILENCE)
    assert [type(e) for e in edges(await events.drain())] == [SpeechStarted, SpeechStopped]


async def test_microphone_open_failure_leaves_no_stt_thread(monkeypatch, config, matcher):
    def denied(**kwargs):
        raise sd.PortAudioError("microphone permission denied")

    monkeypatch.setattr(streaming_transcriber, "from_pretrained", lambda path: object())
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    bus = EventBus(asyncio.get_running_loop())
    speech = SpeechInput(
        config.audio,
        config.listen,
        Path("models"),
        bus,
        matcher,
        matcher,
        lambda: False,
        lambda: False,
        lambda text: True,
        denied,
    )
    await speech.load()
    with pytest.raises(sd.PortAudioError, match="permission denied"):
        speech.open()
    assert "stt" in [thread.name for thread in threading.enumerate()]
    await speech.stop()
    await speech.stop()
    assert "stt" not in [thread.name for thread in threading.enumerate()]


class PairLexicon:
    """Lexicon stand-in that replaces the two words `new york` with `NYC`."""

    def correct_words(self, words: list[Word]) -> tuple[str, list[Correction]]:
        """Returns the corrected text and one correction per replaced pair."""
        texts: list[str] = []
        corrections: list[Correction] = []
        index = 0
        offset = 0
        while index < len(words):
            pair = words[index : index + 2]
            if [word.text for word in pair] == ["new", "york"]:
                corrections.append(
                    Correction(
                        raw_span="new york",
                        term="NYC",
                        term_id="L-1",
                        alias_id=None,
                        method="fuzzy",
                        cost=0.1,
                        start_ts=pair[0].start_ts,
                        end_ts=pair[1].end_ts,
                        start=offset,
                        end=offset + 3,
                    )
                )
                texts.append("NYC")
                offset += 4
                index += 2
            else:
                texts.append(words[index].text)
                offset += len(words[index].text) + 1
                index += 1
        return " ".join(texts), corrections


def tail_input(tail: int) -> SpeechInput:
    """Returns a `SpeechInput` holding only what `_correct_partial` reads."""
    speech = object.__new__(SpeechInput)
    speech._config = SimpleNamespace(partial_tail_words=tail)
    speech._lexicon = PairLexicon()
    speech._reset_partial_correction()
    return speech


@pytest.mark.parametrize(
    "spoken", ["a b new york c d e f g", "new york a b c d e f", "a b c d e f new york"]
)
def test_a_two_word_term_keeps_its_correction_as_it_settles(spoken: str):
    speech = tail_input(3)
    every = [
        Word(text=text, start_ts=float(i), end_ts=i + 0.5)
        for i, text in enumerate(spoken.split())
    ]
    for end in range(1, len(every) + 1):
        text, corrections = speech._correct_partial(every[:end])
        whole, _ = PairLexicon().correct_words(every[:end])
        assert text == whole
        assert all(text[c.start : c.end] == c.term for c in corrections)


async def partial(speech: SpeechInput, *spans: tuple[str, float, float]):
    """Delivers a partial of `spans`, times from the utterance start, and lets the loop run."""
    origin = FakeTranscriber.last.began[0][1]
    words = [Word(text=text, start_ts=origin + a, end_ts=origin + b) for text, a, b in spans]
    text = " ".join(text for text, _, _ in spans)
    FakeTranscriber.last.on_partial(text, words, [], words[-1].end_ts)
    for _ in range(3):
        await asyncio.sleep(0)


async def three_sentences(speech: SpeechInput, transcriber: FakeTranscriber) -> float:
    """Speaks three sentences cut at 1.0 s and 2.0 s; returns the utterance start."""
    feed = Feeder()
    await feed(*[SILENCE] * 20, *[tone(0.9)] * 100)
    transcriber.texts = ["One.", "Two."]
    origin = transcriber.began[0][1]
    await partial(speech, ("One.", 0.2, 0.9), ("Two", 1.1, 1.4))
    await partial(speech, ("Two.", 1.1, 1.9), ("Three", 2.1, 2.4))
    transcriber.texts = ["Three"]
    return origin


async def test_three_sentences_compose_their_fixes_into_one_transcript(setup, matcher):
    speech, events = setup
    transcriber = FakeTranscriber.last
    origin = await three_sentences(speech, transcriber)
    [*_, partial_event] = [e for e in await events.drain() if isinstance(e, PartialTranscript)]
    assert partial_event.raw_text == "One. Two. Three"
    final = await speech.flush()
    assert [start - origin for start, _, _ in transcriber.finals] == pytest.approx([0.0, 1.0, 2.0])
    assert [round(samples / SAMPLE_RATE, 3) for _, samples, _ in transcriber.finals[:2]] == [
        1.0,
        1.0,
    ]
    assert matcher.received[-1].raw_text == final.raw_text == "One. Two. Three"
    assert [word.text for word in final.words] == ["One.", "Two.", "Three"]
    assert final.t_start == pytest.approx(origin)


async def test_a_cut_lands_in_the_gap_and_the_stream_starts_there(setup):
    speech, _ = setup
    transcriber = FakeTranscriber.last
    feed = Feeder()
    await feed(*[SILENCE] * 20, *[tone(0.9)] * 60)
    origin = transcriber.began[0][1]
    await partial(speech, ("One.", 0.2, 0.8), ("Two", 1.2, 1.4))
    utterance_id, cut_ts = transcriber.began[-1]
    assert cut_ts - origin == pytest.approx(1.0)
    assert utterance_id == transcriber.began[0][0]
    total = len(speech.recent_audio(60.0))
    assert len(transcriber.fed[-1]) == total - round(1.0 * SAMPLE_RATE)


async def test_transcript_during_a_pause_returns_the_text_so_far_and_keeps_it_open(setup):
    speech, events = setup
    transcriber = FakeTranscriber.last
    await three_sentences(speech, transcriber)
    feed = Feeder()
    feed.n = 120
    await feed(SILENCE, SILENCE)
    final = await speech.transcript()
    assert final.raw_text == "One. Two. Three"
    assert not [e for e in await events.drain() if isinstance(e, FinalTranscript)]
    assert len(speech.recent_audio(60.0)) > 0
    transcriber.texts = ["Three four"]
    assert (await speech.transcript()).raw_text == "One. Two. Three four"


async def test_abandon_clears_the_fixed_sentences(setup):
    speech, _ = setup
    transcriber = FakeTranscriber.last
    await three_sentences(speech, transcriber)
    speech.abandon()
    transcriber.texts = []
    feed = Feeder()
    feed.n = 200
    await feed(tone(0.9), tone(0.9))
    assert (await speech.flush()).raw_text == "hello"


async def test_a_run_on_stream_near_timed_s_cuts_at_its_latest_silence(setup):
    speech, _ = setup
    transcriber = FakeTranscriber.last
    feed = Feeder()
    await feed(*[SILENCE] * 20, *[tone(0.9)] * 550, *[SILENCE] * 8, *[tone(0.9)] * 30)
    origin = transcriber.began[0][1]
    silence_start = 100.0 + (20 + 550) * BLOCK_S
    await partial(speech, ("run", 0.2, 9.5), ("on", 9.6, 10.0))
    assert len(transcriber.began) == 1
    await partial(speech, ("run", 0.2, 9.5), ("on", 9.6, 19.0), ("stream", 19.1, 19.9))
    assert len(transcriber.began) == 2
    assert transcriber.began[-1][1] == pytest.approx(silence_start + 4 * BLOCK_S)
    assert transcriber.began[-1][1] - origin < transcriber.timed_s


async def test_a_dictation_takes_every_block_and_its_partials_and_returns_its_text(setup, gate):
    speech, events = setup
    feed = Feeder()
    mute(speech, gate, True)
    speech.start_dictation()
    await feed(tone(0.9), SILENCE, tone(0.9))
    queued = await events.drain()
    assert [e.muted for e in queued if isinstance(e, VadFrame)] == [False] * 3
    assert edges(queued) == []
    transcriber = FakeTranscriber.last
    assert transcriber.began[-1][1] == pytest.approx(100.0)
    assert [len(audio) for audio in transcriber.fed[-3:]] == [BLOCK_SIZE] * 3
    words = [Word(text="Hi.", start_ts=100.0, end_ts=100.04), Word(text="Then", start_ts=100.05,
             end_ts=100.08)]
    for _ in range(2):
        transcriber.on_partial("Hi. Then", words, [], 100.1)
    await asyncio.sleep(0)
    text = await speech.finish_dictation()
    assert text == "Hello Hello"
    assert await speech.finish_dictation() == ""


async def test_a_cue_during_a_dictation_leaves_its_stream_alone(setup, gate):
    speech, _ = setup
    feed = Feeder()
    mute(speech, gate, True)
    speech.start_dictation()
    await feed(tone(0.9), tone(0.9))
    transcriber = FakeTranscriber.last
    abandoned, began = transcriber.abandoned, len(transcriber.began)
    speech.set_echo_listening(True)
    speech.set_user_muted(True)
    assert transcriber.abandoned == abandoned
    assert len(transcriber.began) == began


async def test_flush_hands_the_audio_and_the_record_to_the_dump(dumped):
    speech, dump, events = dumped
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9), tone(0.9), SILENCE, SILENCE)
    FakeTranscriber.last.on_partial(
        "hello", [Word(text="hello", start_ts=100.0, end_ts=100.4)], [], 100.5
    )
    await asyncio.sleep(0)
    [partial] = [e for e in await events.drain() if isinstance(e, PartialTranscript)]
    expected = speech.recent_audio(8.0).copy()
    final = await speech.flush()
    [(audio, meta)] = dump.writes
    np.testing.assert_array_equal(audio, expected)
    assert meta["utterance_id"] == final.utterance_id
    assert meta["start_ts"] == pytest.approx(100.0 + 22 * BLOCK_S - 0.3)
    assert meta["closed_by"] == "flush"
    assert meta["final_text"] == final.text == "Hello"
    assert meta["edges"][0]["edge"] == "start"
    assert meta["edges"][-1] == {"edge": "stop", "ts": pytest.approx(100.0 + 23 * BLOCK_S)}
    assert meta["partials"] == [
        {"published_ts": pytest.approx(partial.ts), "audio_end_ts": 100.5, "text": partial.text}
    ]


async def test_abandon_hands_the_open_utterance_to_the_dump(dumped):
    speech, dump, _ = dumped
    feed = Feeder()
    await feed(*[SILENCE] * 20, tone(0.9), tone(0.9))
    expected = speech.recent_audio(8.0).copy()
    speech.abandon()
    [(audio, meta)] = dump.writes
    np.testing.assert_array_equal(audio, expected)
    assert meta["closed_by"] == "abandon"
    assert meta["final_text"] is None
    assert meta["edges"] == [{"edge": "start", "ts": pytest.approx(100.0 + 20 * BLOCK_S)}]
    assert meta["partials"] == []
