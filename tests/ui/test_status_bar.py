from textual.widgets import Input

from jarvis.contracts import (
    OffRecordChanged,
    PlaybackChanged,
    ReadingPaused,
    SpeechStarted,
    SpeechStopped,
    SystemStatus,
    SystemStatusChanged,
    TurnStateChanged,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.status_bar import StatusBar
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
        field = app.query_one(Input)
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


async def test_the_plate_draws_the_names_of_the_systems_that_reported_in_grey():
    async with running() as (bus, app, pilot, _):
        for name in NAMES:
            bus.publish(status(name, "waiting"))
        bus.publish(status("reflection", "ready", 0.5))
        await settle(pilot)
        shown = "".join(painted(app, y) for y in range(app.plate.size.height))
        assert "P-CORES" in shown and "ADC" not in shown and "GPU" not in shown


async def test_the_state_follows_the_reply_and_the_audio():
    async with running() as (bus, app, pilot, _):
        assert bar(app).strip().endswith("idle") and "LOADING" not in bar(app)
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="answer_speaking"))
        await settle(pilot)
        assert "thinking" in bar(app)
        bus.publish(PlaybackChanged(ts=TS, playing=True, utterance_id="U-1"))
        await settle(pilot)
        assert "speaking" in bar(app) and "thinking" not in bar(app)
        bus.publish(PlaybackChanged(ts=TS, playing=False, utterance_id=None))
        await settle(pilot)
        assert "thinking" in bar(app)
        bus.publish(TurnStateChanged(ts=TS, old="answer_speaking", new="idle"))
        await settle(pilot)
        assert bar(app).startswith("○ idle")


async def test_a_written_reply_reads_typing_where_audio_reads_speaking():
    async with running() as (bus, app, pilot, _):
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="answer_speaking"))
        bus.publish(PlaybackChanged(ts=TS, playing=True, utterance_id="U-1", typed=True))
        await settle(pilot)
        assert "typing" in bar(app) and "speaking" not in bar(app)
        bus.publish(PlaybackChanged(ts=TS, playing=False, utterance_id=None, typed=True))
        bus.publish(PlaybackChanged(ts=TS, playing=True, utterance_id="U-2"))
        await settle(pilot)
        assert "speaking" in bar(app) and "typing" not in bar(app)


async def test_off_record_shows_on_the_right():
    async with running() as (bus, app, pilot, _):
        bus.publish(OffRecordChanged(ts=TS, on=True))
        await settle(pilot)
        assert bar(app).startswith("○ idle")
        assert bar(app).endswith("OFF RECORD")
        bus.publish(OffRecordChanged(ts=TS, on=False))
        await settle(pilot)
        assert "OFF RECORD" not in bar(app)


async def test_a_paused_reading_shows_its_mark():
    async with running() as (bus, app, pilot, _):
        bus.publish(ReadingPaused(ts=TS, paused=True))
        await settle(pilot)
        assert bar(app).endswith("READING PAUSED")
        bus.publish(ReadingPaused(ts=TS, paused=False))
        await settle(pilot)
        assert "READING PAUSED" not in bar(app)


async def test_the_owner_speaking_or_pausing_reads_listening_and_never_hearing():
    async with running() as (bus, app, pilot, _):
        for new in ("user_speaking", "user_paused", "user_thinking"):
            bus.publish(TurnStateChanged(ts=TS, old="idle", new=new))
            await settle(pilot)
            assert bar(app).startswith("● listening") and "hearing" not in bar(app)
        assert isinstance(app.bar, StatusBar)
        assert app.bar.word == "listening"
