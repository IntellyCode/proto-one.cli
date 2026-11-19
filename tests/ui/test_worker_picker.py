import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from textual.geometry import Region
from textual.pilot import Pilot
from textual.widget import Widget
from textual.widgets import ContentSwitcher

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import MaintenanceFinished, TurnView, WorkerEvent
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.ui_sources import UiSources
from jarvis.ui.worker_picker import WorkerPicker
from jarvis.ui.worker_row import WorkerRow
from tests.contracts.samples import TS

CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
SIZE = (130, 42)
IDLE = TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)


def worker(task_id: str, ts: float = TS, **fields) -> WorkerEvent:
    event = WorkerEvent(
        ts=ts, task_id=task_id, conversation_id=None, origin_turn_id=None,
        status="running", effort="high", summary=f"running: read /a/b/{task_id}.md and report",
        speech=None, detail=None, sources=[], priority=3, cost_usd=None, error=None,
        core="worker",
    )
    return event.model_copy(update=fields)


async def settle(pilot: Pilot) -> None:
    """Lets the app process the messages queued before the call and those they post."""
    await pilot._wait_for_screen()
    await pilot._wait_for_screen()


async def relayout(pilot: Pilot) -> None:
    """Processes the messages and lays the screen out again after a view changed."""
    pilot.app.refresh()
    await pilot.app.screen.wait_for_refresh()
    await settle(pilot)


def text_of(widget: Widget) -> str:
    """Returns the lines the widget draws, joined by newlines."""
    region = Region(0, 0, widget.outer_size.width, widget.outer_size.height)
    return "\n".join(strip.text for strip in widget.render_lines(region))


@asynccontextmanager
async def running(
    message_worker: Callable[[str, str], Awaitable[str]] | None = None,
    size: tuple[int, int] = SIZE,
) -> AsyncIterator[tuple[EventBus, JarvisTui, Pilot]]:
    bus = EventBus(asyncio.get_running_loop())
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
    app = JarvisTui(bus, CONFIG, sources, "truecolor", message_worker=message_worker)
    async with app.run_test(size=size) as pilot:
        app._poll()
        await settle(pilot)
        yield bus, app, pilot


async def test_only_worker_tasks_are_rows():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1"))
        bus.publish(MaintenanceFinished(ts=TS, role="sleep_agent", job_id="J", summary="2 gists",
                                        cost_usd=None))
        app.show_view("work")
        await settle(pilot)
        assert [row.task_id for row in app.query(WorkerRow)] == ["K-1"]


async def test_every_worker_is_listed_beyond_six_newest_first():
    async with running() as (bus, app, pilot):
        for k in range(1, 10):
            bus.publish(worker(f"K-{k}", TS + k))
        app.show_view("work")
        await settle(pilot)
        assert [row.task_id for row in app.query(WorkerRow)] == [f"K-{k}" for k in range(9, 0, -1)]


async def test_right_expands_and_left_folds_the_selected_row():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", status="done", speech="Done.", sources=["a.md"]))
        app.show_view("work")
        await relayout(pilot)
        app.query_one(WorkerPicker).focus()
        row = app.query_one(WorkerRow)
        await pilot.press("right")
        assert row.expanded
        await pilot.press("left")
        assert not row.expanded


async def test_enter_opens_the_selected_worker():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1"))
        app.show_view("work")
        await relayout(pilot)
        app.query_one(WorkerPicker).focus()
        await pilot.press("enter")
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "worker"
        assert app.worker.task_id == "K-1"


async def test_clicking_a_worker_row_opens_its_worker_view():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1"))
        app.show_view("work")
        await relayout(pilot)
        await pilot.click(WorkerRow, offset=(5, 0))
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "worker"
        assert app.worker.task_id == "K-1"
