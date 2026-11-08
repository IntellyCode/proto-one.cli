import asyncio

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import ListeningChanged, TurnView
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.jarvis_tui import EVENTS, JarvisTui
from jarvis.ui.ui_sources import UiSources

CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
REDUCER = BrainReducer(show_partials=True)
IDLE = TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)


def changed(muted: bool, reason: str) -> ListeningChanged:
    return ListeningChanged(ts=1000.0, muted=muted, reason=reason)


def test_the_reducer_carries_the_gate_and_its_reason():
    state = BrainState()
    REDUCER.apply(state, changed(True, "idle"), 1.0)
    assert (state.user_muted, state.listen_reason) == (True, "idle")
    REDUCER.apply(state, changed(False, "name"), 2.0)
    assert (state.user_muted, state.listen_reason) == (False, "name")


def test_closing_the_gate_clears_the_live_partials():
    state = BrainState(partials={"U-1": "what is"}, partial_corrections={"U-1": []})
    REDUCER.apply(state, changed(True, "said_for_else"), 1.0)
    assert state.partials == {} and state.partial_corrections == {}


def tui():
    sources = UiSources(
        turn=lambda: IDLE,
        human=lambda: None,
        running=lambda: [],
        spent_today=lambda: 0.42,
        clause=lambda: None,
        connection_trouble=lambda: False,
    )
    return JarvisTui(EventBus(asyncio.get_running_loop()), CONFIG, sources, "truecolor")


async def test_the_status_and_live_lines_name_the_reasons():
    app = tui()
    app.state.user_muted = True
    app.state.listen_reason = "idle"
    assert app._status_text().startswith("MUTED · idle · ")
    assert app._live_text().plain == "  Not listening · idle"
    app.state.listen_reason = "said_for_else"
    assert app._status_text().startswith("MUTED · for another · ")
    assert app._live_text().plain == "  Not listening · for another"
    app.state.listen_reason = "owner"
    assert app._status_text().startswith("MUTED · by you · ")
    app.state.user_muted = False
    assert not app._status_text().startswith("MUTED")


def test_the_tui_subscribes_to_the_listening_change():
    assert ListeningChanged in EVENTS
