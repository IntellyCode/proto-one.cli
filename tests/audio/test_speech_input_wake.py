import asyncio
import threading
from concurrent.futures import Future
from pathlib import Path

import numpy as np
import pytest

from jarvis.audio import SpeechInput, speech_input
from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Event,
    FinalTranscript,
    NameHeard,
    PartialTranscript,
    SpeechSegment,
    SpeechStarted,
    SpeechStopped,
    VadFrame,
)
from tests.turns.fakes import tokens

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

    def reset(self):
        """Does nothing."""


class FakeTranscriber:
    """`StreamingTranscriber` that records its generations; `last` is the latest instance."""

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

    timed_s = 20.48

    def final(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: tuple[tuple[float, float], ...] = (),
    ) -> Future[FinalTranscript]:
        """Returns a resolved future holding the final transcript "hello" of `audio`."""
        utterance_id = self.began[-1][0]
        future: Future[FinalTranscript] = Future()
        future.set_result(
            FinalTranscript(
                ts=0.0,
                utterance_id=utterance_id,
                text="hello",
                raw_text="hello",
                words=[],
                tokens=[],
                corrections=[],
                t_start=start_ts,
                t_end=start_ts + len(audio) / SAMPLE_RATE,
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
    """`LexiconMatcher` that leaves the words and the final as they are."""

    def correct_words(self, words):
        """Returns the words joined as they came."""
        return " ".join(word.text for word in words), []

    def correct(self, final: FinalTranscript) -> FinalTranscript:
        """Returns `final` unchanged."""
        return final


class Recorder:
    """Collects every event published on the bus."""

    def __init__(self, bus: EventBus):
        self._bus = bus
        self._subscription = bus.subscribe(Event)

    async def drain(self) -> list[Event]:
        """Returns the events published since the previous drain."""
        subscription, self._subscription = self._subscription, self._bus.subscribe(Event)
        subscription.close()
        return [event async for event in subscription]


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


class Gate:
    """The owner's listening mute, as `SpeechInput` reads it."""

    def __init__(self):
        self.muted = False


def mute(speech: SpeechInput, gate: Gate, muted: bool):
    """Moves the owner's gate and applies its reset, as `Listening` does."""
    gate.muted = muted
    speech.set_user_muted(muted)


@pytest.fixture
def config() -> JarvisConfig:
    config = JarvisConfig.load(Path("config/jarvis.yaml"))
    config.audio = config.audio.model_copy(
        update={"echo_cancel": False, "foreground_gate": False}
    )
    return config


@pytest.fixture
async def setup(monkeypatch, config):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    gate = Gate()
    speech = SpeechInput(
        config.audio,
        config.listen,
        Path("models"),
        bus,
        FakeMatcher(),
        FakeMatcher(),
        lambda: False,
        lambda: gate.muted,
    )
    await speech.load()
    speech.open()
    yield speech, events, gate
    await speech.stop()


async def hear(text: str, end_ts: float):
    """Delivers one partial of `text` from the fake transcriber onto the loop."""
    word_list = []
    thread = threading.Thread(
        target=FakeTranscriber.last.on_partial,
        args=(text, word_list, tokens(text, end_ts), end_ts),
    )
    thread.start()
    thread.join()
    await asyncio.sleep(0)


def of_type[T: Event](events: list[Event], kind: type[T]) -> list[T]:
    return [event for event in events if isinstance(event, kind)]


async def test_muted_blocks_reach_vad_and_the_wake_stream(setup):
    speech, events, gate = setup
    mute(speech, gate, True)
    await Feeder()(tone(0.9), tone(0.9), tone(0.9))
    queued = await events.drain()
    frames = of_type(queued, VadFrame)
    assert [(round(frame.prob, 2), frame.muted) for frame in frames] == [(0.9, True)] * 3
    assert of_type(queued, PartialTranscript) == []
    assert of_type(queued, SpeechStarted) == [] and of_type(queued, SpeechStopped) == []
    assert len(FakeTranscriber.last.began) == 1
    assert len(speech.recent_audio(8.0)) == 0


async def test_a_partial_naming_the_owner_reopens_the_sentence(setup):
    speech, events, gate = setup
    mute(speech, gate, True)
    await Feeder()(*[tone(0.9)] * 40)
    await hear("so I asked, Jarvis,", 101.4)
    queued = await events.drain()
    [heard] = of_type(queued, NameHeard)
    assert heard.hit.sentence_start_ts == pytest.approx(100.6)
    assert heard.hit.keep_start_ts == pytest.approx(100.3)
    first, reopened = FakeTranscriber.last.began
    assert heard.utterance_id == first[0] == reopened[0]
    assert reopened[1] == pytest.approx(heard.hit.keep_start_ts)
    audio = speech.recent_audio(8.0)
    kept = 40 * BLOCK_SIZE - round((heard.hit.keep_start_ts - 100.0) * SAMPLE_RATE)
    assert len(audio) == kept
    assert of_type(queued, SpeechStarted) == [] and of_type(queued, SpeechStopped) == []
    final = await speech.flush()
    assert final.utterance_id == heard.utterance_id
    assert final.t_start == pytest.approx(heard.hit.keep_start_ts)


async def test_half_duplex_drops_blocks_before_the_wake_path(setup):
    speech, events, gate = setup
    mute(speech, gate, True)
    speech.set_muted(True)
    await Feeder()(tone(0.9), tone(0.9), tone(0.9), tone(0.9))
    queued = await events.drain()
    assert [(frame.prob, frame.muted) for frame in of_type(queued, VadFrame)] == [(0.0, True)] * 4
    assert FakeTranscriber.last.began == []
    speech.set_muted(False)
    await Feeder()(tone(0.9), tone(0.9))
    assert len(FakeTranscriber.last.began) == 1


async def test_echo_listening_keeps_a_reopened_utterance_on_deactivation(monkeypatch, config):
    monkeypatch.setattr(speech_input, "MicStream", FakeMic)
    monkeypatch.setattr(speech_input, "VadModel", FakeVad)
    monkeypatch.setattr(speech_input, "StreamingTranscriber", FakeTranscriber)
    playback = False
    bus = EventBus(asyncio.get_running_loop())
    events = Recorder(bus)
    speech = SpeechInput(
        config.audio,
        config.listen,
        Path("models"),
        bus,
        FakeMatcher(),
        FakeMatcher(),
        lambda: playback,
        lambda: False,
    )
    await speech.load()
    speech.open()
    try:
        speech.set_echo_listening(True)
        playback = True
        await Feeder()(tone(0.9), tone(0.9), tone(0.9), tone(0.9))
        assert len(FakeTranscriber.last.began) == 1
        await events.drain()
        await hear("Jarvis, tell me more about that", 100.2)
        [heard] = of_type(await events.drain(), NameHeard)
        playback = False
        speech.set_echo_listening(False)
        await hear("and then what", 100.6)
        [partial] = of_type(await events.drain(), PartialTranscript)
        assert partial.utterance_id == heard.utterance_id
        assert len(speech.recent_audio(8.0)) > 0
    finally:
        await speech.stop()


async def test_a_stopped_wake_segment_publishes_its_start_stop_and_segment(setup):
    speech, events, gate = setup
    mute(speech, gate, True)
    await Feeder()(tone(0.9), tone(0.9), SILENCE, SILENCE, SILENCE)
    await events.drain()
    await hear("Jarvis?", 100.5)
    queued = await events.drain()
    [started] = of_type(queued, SpeechStarted)
    [stopped] = of_type(queued, SpeechStopped)
    [segment] = of_type(queued, SpeechSegment)
    [heard] = of_type(queued, NameHeard)
    assert isinstance(started, SpeechStarted) and isinstance(stopped, SpeechStopped)
    assert (started.utterance_id, stopped.utterance_id) == (heard.utterance_id,) * 2
    assert segment.utterance_id == heard.utterance_id
    assert started.onset_ts == pytest.approx(100.0)
    assert stopped.offset_ts == pytest.approx(100.0 + 2 * BLOCK_S)
    assert segment.end_ts == stopped.offset_ts
    assert len(segment.samples) == round((segment.end_ts - segment.start_ts) * SAMPLE_RATE)
    assert len(speech.recent_audio(8.0)) > 0
