from textual.widgets import Input

from jarvis.contracts import (
    PlaybackChanged,
    SpeechStarted,
    SpeechStopped,
    SystemStatus,
    SystemStatusChanged,
    TurnStateChanged,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_part import PARTS
from jarvis.ui.die_stage import BLOCK_SYSTEMS, ENCLOSURE, LABEL, LIT, STAGE_S, stages
from jarvis.ui.status_bar import StatusBar
from tests.contracts.samples import TS
from tests.ui.test_jarvis_tui import running, settle

REDUCER = BrainReducer(show_partials=True)
NAMES = ["database", "vad", "parakeet", "pocket_tts", "mind", "voice", "heartbeat"]
FUNCTIONS = {part.function for part in PARTS}


def status(name: str, phase: str, took_s: float | None = None, detail: str | None = None):
    return SystemStatusChanged(
        ts=TS, status=SystemStatus(system=name, status=phase, detail=detail, took_s=took_s)
    )


def registered(*events: SystemStatusChanged, at: float = 1.0) -> BrainState:
    state = BrainState()
    for event in events:
        REDUCER.apply(state, event, at)
    return state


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


def test_a_block_shows_its_name_then_its_enclosure_as_its_systems_report():
    waiting = [status(name, "waiting") for name in NAMES]
    state = registered(*waiting)
    levels, dark = stages(state, FUNCTIONS, 5.0)
    assert set(levels.values()) == {0} and not dark
    REDUCER.apply(state, status("database", "ready", 0.1), 5.0)
    REDUCER.apply(state, status("vad", "ready", 0.1), 5.0)
    assert stages(state, FUNCTIONS, 5.0)[0]["memory"] == LABEL
    assert stages(state, FUNCTIONS, 5.0 + 2 * STAGE_S)[0]["memory"] == ENCLOSURE
    assert stages(state, FUNCTIONS, 5.0 + 2 * STAGE_S)[0]["responder"] == 0
    REDUCER.apply(state, status("parakeet", "loading"), 6.0)
    assert stages(state, FUNCTIONS, 9.0)[0]["ear"] == LABEL
    REDUCER.apply(state, status("parakeet", "ready", 0.5), 9.0)
    assert stages(state, FUNCTIONS, 9.0 + 2 * STAGE_S)[0]["ear"] == ENCLOSURE


def test_every_block_lights_when_the_mind_and_the_voice_report():
    state = registered(*[status(name, "waiting") for name in NAMES])
    REDUCER.apply(state, status("mind", "ready", 1.0), 2.0)
    assert LIT not in stages(state, FUNCTIONS, 3.0)[0].values()
    REDUCER.apply(state, status("voice", "ready", 1.0), 2.0)
    levels, dark = stages(state, FUNCTIONS, 2.0)
    assert set(levels.values()) == {LIT} and not dark
    REDUCER.apply(state, status("vad", "failed", 0.1, "no model"), 3.0)
    assert stages(state, FUNCTIONS, 3.0)[1] == {BLOCK_SYSTEMS["vad"]}


def test_the_ear_appears_and_everything_lights_when_the_microphone_reports():
    state = registered(*[status(name, "waiting") for name in [*NAMES, "microphone"]])
    for name in ("vad", "parakeet", "mind", "voice"):
        REDUCER.apply(state, status(name, "ready", 0.1), 2.0)
    levels, _ = stages(state, FUNCTIONS, 5.0)
    assert levels["ear"] == 0 and LIT not in levels.values()
    REDUCER.apply(state, status("microphone", "ready", 0.1), 6.0)
    assert stages(state, FUNCTIONS, 6.0)[0] == dict.fromkeys(FUNCTIONS, LIT)


def test_a_block_goes_dark_when_its_systems_close():
    state = registered(*[status(name, "ready", 0.1) for name in NAMES])
    state.closing = True
    assert stages(state, FUNCTIONS, 3.0)[1] == frozenset()
    REDUCER.apply(state, status("heartbeat", "closed", 0.1), 3.0)
    REDUCER.apply(state, status("voice", "closing"), 3.0)
    assert stages(state, FUNCTIONS, 3.0)[1] == {"pulse"}
    for name in ("voice", "pocket_tts", "mind", "parakeet", "vad", "database"):
        REDUCER.apply(state, status(name, "closed", 0.1), 4.0)
    levels, dark = stages(state, FUNCTIONS, 4.0)
    assert set(levels.values()) == {LIT} and dark == FUNCTIONS


async def test_the_screen_starts_empty_and_the_input_waits_for_the_mind_and_the_voice():
    async with running() as (bus, app, pilot, _):
        for name in NAMES:
            bus.publish(status(name, "waiting"))
        await settle(pilot)
        field = app.query_one(Input)
        assert app.screen.has_class("booting") and field.disabled and field.placeholder == ""
        assert all(not painted(app, y).strip() for y in range(app.plate.size.height))
        bus.publish(status("mind", "ready", 1.0))
        await settle(pilot)
        assert field.disabled
        bus.publish(status("voice", "ready", 0.4))
        await settle(pilot)
        assert not field.disabled and app.focused is field and not app.screen.has_class("booting")
        assert any(painted(app, y).strip() for y in range(app.plate.size.height))
        assert field.placeholder == "type to Jarvis · empty Enter stops speech"


async def test_the_plate_draws_the_names_of_the_systems_that_reported_in_grey():
    async with running() as (bus, app, pilot, _):
        for name in NAMES:
            bus.publish(status(name, "waiting"))
        bus.publish(status("mind", "ready", 0.5))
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


async def test_the_owner_speaking_or_pausing_reads_listening_and_never_hearing():
    async with running() as (bus, app, pilot, _):
        for new in ("user_speaking", "user_paused", "user_thinking"):
            bus.publish(TurnStateChanged(ts=TS, old="idle", new=new))
            await settle(pilot)
            assert bar(app).startswith("● listening") and "hearing" not in bar(app)
        assert isinstance(app.bar, StatusBar)
        assert app.bar.word == "listening"
