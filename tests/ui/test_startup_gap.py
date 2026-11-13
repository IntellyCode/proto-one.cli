import asyncio

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import SystemStatus, TurnView
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.status_line import loading
from jarvis.ui.ui_sources import UiSources

CONFIG = UiConfig(
    show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto"
)
IDLE = TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)


async def test_systems_reported_between_construction_and_mount_leave_loading():
    systems = {
        name: SystemStatus(system=name, status="waiting", detail=None, took_s=None)
        for name in ("mind", "reflection")
    }
    sources = UiSources(
        turn=lambda: IDLE,
        human=lambda: None,
        running=lambda: [],
        clause=lambda: None,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: systems,
        feed=lambda task_id: [],
        feed_size=500,
    )
    app = JarvisTui(EventBus(asyncio.get_running_loop()), CONFIG, sources, "truecolor")
    assert loading(app.state.systems)
    for name in systems:
        systems[name] = SystemStatus(system=name, status="ready", detail=None, took_s=0.0)
    async with app.run_test(size=(130, 42)) as pilot:
        await pilot.pause()
        assert not loading(app.state.systems)
