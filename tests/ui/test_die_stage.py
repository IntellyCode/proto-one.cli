from jarvis.contracts import SystemStatus, SystemStatusChanged
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_part import PARTS
from jarvis.ui.die_stage import BLOCK_SYSTEMS, ENCLOSURE, LABEL, LIT, STAGE_S, stages, staging
from tests.contracts.samples import TS

REDUCER = BrainReducer(show_partials=True)
NAMES = ["database", "vad", "parakeet", "pocket_tts", "mind", "reflection", "heartbeat"]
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


def test_every_block_lights_when_the_mind_reports():
    state = registered(*[status(name, "waiting") for name in NAMES])
    assert LIT not in stages(state, FUNCTIONS, 3.0)[0].values()
    REDUCER.apply(state, status("mind", "ready", 1.0), 2.0)
    levels, dark = stages(state, FUNCTIONS, 2.0)
    assert set(levels.values()) == {LIT} and not dark
    REDUCER.apply(state, status("vad", "failed", 0.1, "no model"), 3.0)
    assert stages(state, FUNCTIONS, 3.0)[1] == {BLOCK_SYSTEMS["vad"]}


def test_the_ear_appears_and_everything_lights_when_the_microphone_reports():
    state = registered(*[status(name, "waiting") for name in [*NAMES, "microphone"]])
    for name in ("vad", "parakeet", "mind"):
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
    REDUCER.apply(state, status("reflection", "closing"), 3.0)
    assert stages(state, FUNCTIONS, 3.0)[1] == {"pulse"}
    for name in ("reflection", "pocket_tts", "mind", "parakeet", "vad", "database"):
        REDUCER.apply(state, status(name, "closed", 0.1), 4.0)
    levels, dark = stages(state, FUNCTIONS, 4.0)
    assert set(levels.values()) == {LIT} and dark == FUNCTIONS


def test_a_failed_system_darkens_its_function_after_loading():
    state = registered(*[status(name, "waiting") for name in [*NAMES, "microphone"]])
    for name in ("vad", "parakeet", "mind"):
        REDUCER.apply(state, status(name, "ready", 0.1), 2.0)
    REDUCER.apply(state, status("microphone", "ready", 0.1), 6.0)
    assert stages(state, FUNCTIONS, 6.0)[1] == frozenset()
    REDUCER.apply(state, status("vad", "failed", 0.1, "no model"), 7.0)
    assert stages(state, FUNCTIONS, 7.0)[1] == {BLOCK_SYSTEMS["vad"]}


def test_while_closing_a_function_without_systems_darkens_when_every_system_is_down():
    state = registered(*[status(name, "ready", 0.1) for name in NAMES])
    state.closing = True
    assert "self" not in stages(state, FUNCTIONS, 3.0)[1]
    for name in NAMES:
        REDUCER.apply(state, status(name, "closed", 0.1), 4.0)
    assert "self" in stages(state, FUNCTIONS, 4.0)[1]


def test_staging_holds_for_one_and_a_half_stages_after_the_last_report():
    state = registered(*[status(name, "waiting") for name in NAMES])
    state.reported_at = {"database": 1.0}
    assert staging(state, 1.0 + STAGE_S)
    assert not staging(state, 1.0 + 2 * STAGE_S)


def test_staging_ends_once_loading_ends():
    state = registered(*[status(name, "waiting") for name in NAMES])
    state.reported_at = {"database": 1.0}
    assert staging(state, 1.1)
    REDUCER.apply(state, status("mind", "ready", 0.1), 1.1)
    REDUCER.apply(state, status("microphone", "ready", 0.1), 1.1)
    assert not staging(state, 1.1)
