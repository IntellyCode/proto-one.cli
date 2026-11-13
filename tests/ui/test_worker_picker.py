import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from textual.pilot import Pilot
from textual.widgets import Input

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import MaintenanceFinished, TurnView, WorkerEvent, WorkerStep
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
    open_worker: Callable[[str], None] | None = None,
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
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor", open_worker=open_worker)
    async with app.run_test(size=SIZE) as pilot:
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
        bus.publish(WorkerStep(ts=TS + 2, task_id="K-1", core="worker", line="reading the grant"))
        await settle(pilot)
        assert picker.highlighted_option.id == "K-2"
        assert "reading the grant" in str(picker.get_option("K-1").prompt)


async def test_enter_posts_the_selected_task():
    opened: list[str] = []

    def open_worker(task_id: str) -> None:
        opened.append(task_id)

    async with running(open_worker) as (bus, app, pilot):
        bus.publish(worker("K-1", TS))
        bus.publish(worker("K-2", TS + 1))
        app.show_view("work")
        await settle(pilot)
        app.query_one(WorkerPicker).focus()
        await pilot.press("down", "enter")
        await settle(pilot)
        assert opened == ["K-1"]


async def test_keys_and_timers_run_while_a_worker_opens():
    gate = asyncio.Event()
    pending: list[asyncio.Task[None]] = []

    def open_worker(task_id: str) -> None:
        pending.append(asyncio.create_task(gate.wait()))

    try:
        async with running(open_worker) as (bus, app, pilot):
            bus.publish(worker("K-1", TS))
            app.show_view("work")
            await settle(pilot)
            app.query_one(WorkerPicker).focus()
            await pilot.press("down", "enter")
            await settle(pilot)
            fired = asyncio.Event()
            app.set_timer(0.05, fired.set)
            await asyncio.wait_for(fired.wait(), 5)
            app.query_one(Input).focus()
            await asyncio.wait_for(pilot.press("h", "i"), 5)
            await settle(pilot)
            assert app.query_one(Input).value == "hi"
            await asyncio.wait_for(pilot.press("ctrl+d"), 5)
            await settle(pilot)
            assert app.quit_requested.is_set()
            assert len(pending) == 1
            assert not pending[0].done()
    finally:
        gate.set()
        await asyncio.gather(*pending)


async def test_ctrl_left_opens_the_highlighted_worker_on_the_work_page():
    opened: list[str] = []

    def open_worker(task_id: str) -> None:
        opened.append(task_id)

    async with running(open_worker) as (bus, app, pilot):
        bus.publish(worker("K-1", TS))
        bus.publish(worker("K-2", TS + 1))
        app.show_view("work")
        await settle(pilot)
        app.query_one(WorkerPicker).highlighted = 1
        app.query_one(Input).focus()
        await pilot.press("ctrl+left")
        await settle(pilot)
        assert opened == ["K-2"]


async def test_ctrl_left_moves_the_cursor_off_the_work_page():
    opened: list[str] = []

    def open_worker(task_id: str) -> None:
        opened.append(task_id)

    async with running(open_worker) as (bus, app, pilot):
        app.show_view("transcript")
        app.query_one(Input).focus()
        await pilot.press(*"hello world")
        await pilot.press("end")
        await pilot.press("ctrl+left")
        await settle(pilot)
        assert opened == []
        assert 0 < app.query_one(Input).cursor_position < 11
