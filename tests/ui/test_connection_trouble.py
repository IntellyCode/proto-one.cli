import asyncio
import time

from textual.widgets import Static

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import TurnView
from jarvis.ui.die_captions import Caption, caption_text
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.palette import WARM
from jarvis.ui.ui_sources import UiSources

CONFIG = UiConfig(
    show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto"
)
SIZE = (130, 42)
IDLE = TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)


def sources(trouble: list[bool]) -> UiSources:
    """Returns pull values whose connection trouble follows `trouble`."""
    return UiSources(
        turn=lambda: IDLE,
        human=lambda: None,
        running=lambda: [],
        clause=lambda: None,
        connection_trouble=lambda: trouble[0],
        playing=lambda: False,
        systems=lambda: {},
        feed=lambda task_id: [],
        feed_size=500,
    )


def ear(app: JarvisTui) -> Caption:
    return caption_text(app.state, time.monotonic())["ear"]


async def test_the_status_and_the_ear_caption_show_trouble_until_it_clears():
    trouble = [True]
    app = JarvisTui(
        EventBus(asyncio.get_running_loop()), CONFIG, sources(trouble), "truecolor"
    )
    async with app.run_test(size=SIZE) as pilot:
        app._poll()
        await pilot.pause()
        assert "TROUBLE" in str(app.query_one("#status", Static).render())
        assert ear(app)[:2] == ("trouble", WARM)
        trouble[0] = False
        app._poll()
        await pilot.pause()
        assert "TROUBLE" not in str(app.query_one("#status", Static).render())
        assert ear(app)[0] == "idle"
