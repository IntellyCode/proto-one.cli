import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from textual.pilot import Pilot
from textual.widgets import ContentSwitcher, Input

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import MaintenanceFinished, TurnView, WorkerEvent, WorkerStream
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.ui_sources import UiSources
from jarvis.ui.worker_picker import WorkerPicker
from tests.contracts.samples import TS

CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
SIZE = (130, 42)
IDLE = TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)


def worker(task_id: str, ts: float = TS) -> WorkerEvent:
    return WorkerEvent(
        ts=ts, task_id=task_id, conversation_id=None, origin_turn_id=None, kind="research",
        status="running", effort="high", summary=f"{task_id} is reading", speech=None,
        detail=None, sources=[], priority=3, cost_usd=None, error=None, core="worker",
    )


async def settle(pilot: Pilot) -> None:
    """Lets the app process the messages queued before the call and those they post."""
    await pilot._wait_for_screen()
    await pilot._wait_for_screen()


@asynccontextmanager
async def running(
    message_worker: Callable[[str, str], Awaitable[str]] | None = None,
    feed: Callable[[str], list[WorkerStream]] | None = None,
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
        feed=feed or (lambda task_id: []),
        feed_size=500,
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor", message_worker=message_worker)
    async with app.run_test(size=size) as pilot:
        app._poll()
        await settle(pilot)
        yield bus, app, pilot


async def test_only_worker_tasks_are_options():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1"))
        bus.publish(MaintenanceFinished(ts=TS, role="sleep_agent", job_id="J", summary="2 gists",
                                        cost_usd=None))
        app.show_view("work")
        await settle(pilot)
        assert [option.id for option in app.query_one(WorkerPicker).options] == ["K-1"]


async def test_show_keeps_the_highlighted_task():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", TS))
        bus.publish(worker("K-2", TS + 1))
        app.show_view("work")
        await settle(pilot)
        picker = app.query_one(WorkerPicker)
        picker.highlighted = 1
        bus.publish(WorkerStream(ts=TS + 2, task_id="K-1", core="worker", seq=1, kind="call",
                                 text="reading the grant"))
        await settle(pilot)
        assert picker.highlighted_option.id == "K-2"
        assert "reading the grant" in str(picker.get_option("K-1").prompt)


async def test_every_worker_is_listed_beyond_six():
    async with running() as (bus, app, pilot):
        for k in range(1, 10):
            bus.publish(worker(f"K-{k}", TS + k))
        app.show_view("work")
        await settle(pilot)
        picker = app.query_one(WorkerPicker)
        assert [option.id for option in picker.options] == [f"K-{k}" for k in range(1, 10)]


async def test_a_row_shows_core_model_effort_status_and_the_digest():
    async with running() as (bus, app, pilot):
        event = worker("K-1").model_copy(update={"core": "Core 2", "model": "sonnet"})
        bus.publish(event)
        bus.publish(WorkerStream(ts=TS, task_id="K-1", core="Core 2", seq=1, kind="text",
                                 text="Reading the budget."))
        bus.publish(WorkerStream(ts=TS, task_id="K-1", core="Core 2", seq=2, kind="call",
                                 text="Read /b.md"))
        app.show_view("work")
        await settle(pilot)
        option = app.query_one(WorkerPicker).get_option("K-1")
        assert option.prompt.plain == (
            "Core 2 · sonnet high · running\nReading the budget. · Read /b.md"
        )


async def test_the_list_scrolls_when_focused():
    async with running(size=(130, 30)) as (bus, app, pilot):
        for k in range(12):
            bus.publish(worker(f"K-{k}", TS + k))
        app.show_view("work")
        await settle(pilot)
        picker = app.query_one(WorkerPicker)
        picker.focus()
        for _ in range(12):
            await pilot.press("down")
        await settle(pilot)
        assert picker.highlighted == 11
        assert picker.scroll_offset.y > 0


async def test_ctrl_left_moves_the_cursor_on_every_page():
    async with running() as (bus, app, pilot):
        for view in ("transcript", "work"):
            app.show_view(view)
            field = app.query_one(Input)
            field.clear()
            field.focus()
            await pilot.press(*"hello world")
            await pilot.press("end")
            await pilot.press("ctrl+left")
            await settle(pilot)
            assert app.query_one(ContentSwitcher).current == view
            assert 0 < field.cursor_position < 11
