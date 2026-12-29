import asyncio

import pytest

from jarvis.audio.transcription import Transcription
from jarvis.bus import EventBus
from jarvis.contracts import (
    ListeningChanged,
    TranscriptionChanged,
    TranscriptionToggleRequested,
    VadFrame,
)
from tests.turns.fakes import settle


class FakeListening:
    """The listening gate's transcription side: records how the gate closes."""

    def __init__(self):
        self.calls: list[str] = []

    def mute_for_transcription(self):
        """Records a close at once."""
        self.calls.append("close now")


class FakeSpeechInput:
    """Records dictation starts and returns the configured text at the finish."""

    def __init__(self):
        self.started = 0
        self.finished = 0
        self.text = "First sentence. Second one?"
        self.fail = False
        self.release = asyncio.Event()
        self.release.set()

    def start_dictation(self):
        """Counts the start."""
        self.started += 1

    def finish_dictation(self):
        """Counts the finish and returns the coroutine of the recording's text."""
        self.finished += 1
        return self._text()

    async def _text(self) -> str:
        await asyncio.sleep(0)
        await self.release.wait()
        if self.fail:
            raise RuntimeError("stt thread gone")
        return self.text


class FakeTyper:
    """Records each paste."""

    def __init__(self):
        self.pasted: list[str] = []

    async def paste(self, text: str):
        """Records the text that went on the clipboard and in with Command-V."""
        self.pasted.append(text)


class FakeBadge:
    """Records the badge's lifetime, states and levels."""

    def __init__(self):
        self.calls: list[str] = []
        self.levels: list[float] = []

    async def start(self):
        """Records the badge's start."""
        self.calls.append("start")

    async def close(self):
        """Records the badge's end."""
        self.calls.append("close")

    def state(self, name: str):
        """Records a state."""
        self.calls.append(name)

    def level(self, rms: float):
        """Records a level."""
        self.levels.append(rms)


class Setup:
    """A `Transcription` over fakes, with the changes it publishes."""

    def __init__(self, bus: EventBus):
        self.bus = bus
        self.listening = FakeListening()
        self.speech_in = FakeSpeechInput()
        self.typer = FakeTyper()
        self.badge = FakeBadge()
        self.changes = bus.subscribe(TranscriptionChanged)
        self.mode = Transcription(
            bus,
            lambda: self.speech_in,
            self.typer,
            self.badge,
            self.listening.mute_for_transcription,
        )

    async def changed(self) -> list[tuple[bool, str]]:
        """Returns the changes published since the previous call."""
        await settle()
        subscription, self.changes = self.changes, self.bus.subscribe(TranscriptionChanged)
        subscription.close()
        return [(event.on, event.source) async for event in subscription]

    def press(self):
        """Presses the transcription key."""
        self.bus.publish(TranscriptionToggleRequested(ts=0.0))


@pytest.fixture
async def setup():
    bus = EventBus(asyncio.get_running_loop())
    setup = Setup(bus)
    task = asyncio.create_task(setup.mode.run())
    await settle()
    yield setup
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_the_key_starts_a_recording_and_closes_the_gate(setup):
    setup.press()
    assert await setup.changed() == [(True, "key")]
    assert setup.mode.on
    assert setup.listening.calls == ["close now"]
    assert setup.speech_in.started == 1
    assert setup.badge.calls == ["start", "recording"]


async def test_the_key_again_pastes_the_whole_text_once(setup):
    setup.press()
    setup.press()
    assert await setup.changed() == [(True, "key"), (False, "key")]
    assert setup.speech_in.finished == 1
    assert setup.typer.pasted == ["First sentence. Second one?"]
    assert setup.badge.calls == ["start", "recording", "finishing", "pasted"]
    assert setup.listening.calls == ["close now"]


async def test_a_recording_with_no_words_pastes_nothing(setup):
    setup.speech_in.text = "  "
    setup.press()
    setup.press()
    await setup.changed()
    assert setup.typer.pasted == []
    assert setup.badge.calls[-1] == "pasted"


async def test_a_failed_finish_hides_the_badge_and_keeps_running(setup):
    setup.speech_in.fail = True
    setup.press()
    setup.press()
    await setup.changed()
    assert setup.typer.pasted == []
    assert setup.badge.calls[-1] == "hidden"
    setup.speech_in.fail = False
    setup.press()
    assert await setup.changed() == [(True, "key")]


async def test_an_opening_of_the_gate_ends_the_recording_and_pastes(setup):
    setup.press()
    setup.bus.publish(ListeningChanged(ts=1.0, muted=False, reason="owner"))
    assert await setup.changed() == [(True, "key"), (False, "unmute")]
    assert setup.typer.pasted == ["First sentence. Second one?"]


async def test_levels_reach_the_badge_only_while_recording(setup):
    setup.bus.publish(VadFrame(ts=0.0, prob=0.0, rms=0.1, muted=False))
    await settle()
    setup.press()
    await settle()
    setup.bus.publish(VadFrame(ts=1.0, prob=0.0, rms=0.2, muted=False))
    await settle()
    assert setup.badge.levels == [0.2]


async def test_the_badge_closes_with_the_mode():
    bus = EventBus(asyncio.get_running_loop())
    setup = Setup(bus)
    task = asyncio.create_task(setup.mode.run())
    await settle()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert setup.badge.calls == ["start", "close"]


async def test_a_quick_stop_and_start_pastes_once_and_keeps_the_second_badge(setup):
    setup.speech_in.release.clear()
    setup.press()
    setup.press()
    setup.press()
    await settle()
    assert setup.speech_in.started == 2
    assert setup.badge.calls == ["start", "recording", "finishing", "recording"]
    setup.speech_in.release.set()
    await settle()
    assert setup.typer.pasted == ["First sentence. Second one?"]
    assert setup.badge.calls == ["start", "recording", "finishing", "recording"]
    assert setup.mode.on
