import re

from jarvis.contracts import (
    ListeningChanged,
    MindActivity,
    OffRecordChanged,
    PlaybackChanged,
    SpeechStarted,
    SpeechStopped,
    SystemStatus,
    SystemStatusChanged,
    TranscriptionChanged,
    TurnStateChanged,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.message_box import MessageBox
from tests.contracts.samples import TS
from tests.ui.test_jarvis_tui import running, settle

REDUCER = BrainReducer(show_partials=True)
NAMES = ["database", "vad", "parakeet", "pocket_tts", "mind", "reflection", "heartbeat"]


def status(name: str, phase: str, took_s: float | None = None, detail: str | None = None):
    return SystemStatusChanged(
        ts=TS, status=SystemStatus(system=name, status=phase, detail=detail, took_s=took_s)
    )


def bar(app) -> str:
    return str(app.bar.render())


def painted(app, y: int) -> str:
    return "".join(segment.text for segment in app.plate.render_line(y))


def test_the_reducer_follows_playback_speech_and_systems():
    state = BrainState()
    REDUCER.apply(state, PlaybackChanged(ts=TS, playing=True, utterance_id="U-1"), 1.0)
    REDUCER.apply(state, SpeechStarted(ts=TS, utterance_id="U-1", onset_ts=TS), 1.0)
    REDUCER.apply(state, status("mind", "loading"), 1.0)
    assert state.playing and state.speech_active and state.systems["mind"].status == "loading"
    assert state.reported_at == {}
    REDUCER.apply(state, PlaybackChanged(ts=TS, playing=False, utterance_id=None), 2.0)
    REDUCER.apply(state, SpeechStopped(ts=TS, utterance_id="U-1", offset_ts=TS), 2.0)
    REDUCER.apply(state, status("mind", "ready", 1.2), 2.0)
    assert not state.playing and not state.speech_active
    assert state.systems["mind"].took_s == 1.2 and state.reported_at == {"mind": 2.0}


async def test_the_screen_starts_empty_and_the_input_waits_for_the_mind():
    async with running() as (bus, app, pilot, _):
        for name in NAMES:
            bus.publish(status(name, "waiting"))
        await settle(pilot)
        field = app.query_one(MessageBox)
        assert app.screen.has_class("booting") and field.disabled and field.placeholder == ""
        assert all(not painted(app, y).strip() for y in range(app.plate.size.height))
        bus.publish(status("reflection", "ready", 0.4))
        await settle(pilot)
        assert field.disabled
        bus.publish(status("mind", "ready", 1.0))
        await settle(pilot)
        assert not field.disabled and app.focused is field and not app.screen.has_class("booting")
        assert any(painted(app, y).strip() for y in range(app.plate.size.height))
        assert field.placeholder == "type to Jarvis · empty Enter stops speech"


async def read(bus, app, pilot, *events) -> str:
    for event in events:
        bus.publish(event)
    await settle(pilot)
    text = bar(app).split("   ")[0].strip()
    return re.sub("[⠙⠹⠸⠼⠴⠦⠧⠇⠏]", "⠋", text)


def mind(generating: bool, tool: bool = False) -> MindActivity:
    return MindActivity(ts=TS, generating=generating, tool=tool)


def turn(new: str, old: str = "idle") -> TurnStateChanged:
    return TurnStateChanged(ts=TS, old=old, new=new)


def play(playing: bool, typed: bool = False) -> PlaybackChanged:
    return PlaybackChanged(
        ts=TS, playing=playing, utterance_id="U-1" if playing else None, typed=typed
    )


async def test_the_bar_reads_idle_when_all_three_slots_are_empty():
    async with running() as (bus, app, pilot, _):
        assert bar(app).strip() == "○ idle"


async def test_the_audio_slot_words():
    async with running() as (bus, app, pilot, _):
        assert await read(bus, app, pilot, turn("user_speaking")) == "● listening"
        assert await read(bus, app, pilot, turn("user_paused", "user_speaking")) == "● listening"
        assert await read(bus, app, pilot, turn("idle", "user_paused")) == "○ idle"
        assert await read(bus, app, pilot, play(True)) == "▶ speaking"
        assert await read(bus, app, pilot, play(True, typed=True)) == "▶ typing"
        assert await read(bus, app, pilot, play(False)) == "○ idle"
        muted = ListeningChanged(ts=TS, muted=True, reason="owner")
        assert await read(bus, app, pilot, muted) == "○ quiet"


async def test_the_mind_slot_follows_generation_and_excludes_speaking():
    async with running() as (bus, app, pilot, _):
        assert await read(bus, app, pilot, mind(True)) == "○ quiet · ⠋ thinking"
        assert await read(bus, app, pilot, play(True)) == "▶ speaking"
        assert await read(bus, app, pilot, play(False)) == "○ quiet · ⠋ thinking"
        assert await read(bus, app, pilot, mind(False)) == "○ idle"


async def test_the_hands_slot_follows_tools_and_combines():
    async with running() as (bus, app, pilot, _):
        assert await read(bus, app, pilot, mind(True, True)) == "○ quiet · ⠋ thinking · ◆ working"
        assert await read(bus, app, pilot, mind(False, True)) == "○ quiet · ◆ working"
        assert await read(bus, app, pilot, turn("user_speaking")) == "● listening · ◆ working"
        both = "● listening · ⠋ thinking · ◆ working"
        assert await read(bus, app, pilot, mind(True, True)) == both
        assert await read(bus, app, pilot, turn("idle", "user_speaking"), play(True)) == (
            "▶ speaking · ◆ working"
        )
        assert await read(bus, app, pilot, mind(False, False), play(False)) == "○ idle"


async def test_a_failed_microphone_shows_its_detail_on_the_right():
    async with running() as (bus, app, pilot, _):
        bus.publish(status("microphone", "failed", detail="microphone silent; restart Jarvis"))
        await settle(pilot)
        assert bar(app).endswith("microphone silent; restart Jarvis")


async def test_every_failed_system_shows_its_detail_in_the_systems_order():
    async with running() as (bus, app, pilot, _):
        bus.publish(status("microphone", "failed", detail="audio helper stopped"))
        bus.publish(status("hotkeys", "failed", detail="hot-key helper stopped"))
        bus.publish(status("mind", "ready"))
        await settle(pilot)
        assert bar(app).endswith("audio helper stopped   hot-key helper stopped")


async def test_off_record_shows_on_the_right():
    async with running() as (bus, app, pilot, _):
        bus.publish(OffRecordChanged(ts=TS, on=True))
        await settle(pilot)
        assert bar(app).startswith("○ idle")
        assert bar(app).endswith("OFF RECORD")
        bus.publish(OffRecordChanged(ts=TS, on=False))
        await settle(pilot)
        assert "OFF RECORD" not in bar(app)


async def test_transcription_reads_transcribing_in_the_audio_slot_and_returns_after():
    async with running() as (bus, app, pilot, _):
        on = TranscriptionChanged(ts=TS, on=True, source="key")
        assert await read(bus, app, pilot, on, turn("user_speaking")) == "▶ transcribing"
        off = TranscriptionChanged(ts=TS, on=False, source="key")
        assert await read(bus, app, pilot, off) == "● listening"


async def test_the_mute_mark_reads_transcribing_while_transcription_is_on():
    async with running() as (bus, app, pilot, _):
        bus.publish(ListeningChanged(ts=TS, muted=True, reason="transcribe"))
        bus.publish(TranscriptionChanged(ts=TS, on=True, source="key"))
        await settle(pilot)
        assert bar(app).endswith("⠒⠒⠒ TRANSCRIBING")
        bus.publish(TranscriptionChanged(ts=TS, on=False, source="key"))
        await settle(pilot)
        assert bar(app).endswith("⠒⠒⠒ MUTED")
