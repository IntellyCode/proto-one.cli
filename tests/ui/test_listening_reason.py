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
        clause=lambda: None,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: {},
        feed=lambda task_id: [],
        feed_size=500,
    )
    return JarvisTui(EventBus(asyncio.get_running_loop()), CONFIG, sources, "truecolor")


async def test_the_header_shows_the_muted_indicator_beside_an_idle_state():
    app = tui()
    async with app.run_test(size=(130, 42)):
        app.state.user_muted = True
        app._redraw()
        text = str(app.bar.render())
        assert text.startswith("○ idle") and text.rstrip().endswith("⠒⠒⠒ MUTED")
        assert "Not listening" not in text
        app.state.user_muted = False
        app._redraw()
        assert "MUTED" not in str(app.bar.render())


def test_the_tui_subscribes_to_the_listening_change():
    assert ListeningChanged in EVENTS
