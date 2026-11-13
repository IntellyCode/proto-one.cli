import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import pytest
from textual.pilot import Pilot
from textual.widgets import ContentSwitcher, Input, RichLog

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    StopRequested,
    TurnRecorded,
    TurnView,
    UserTextSubmitted,
    WorkerEvent,
    WorkerStream,
)
from jarvis.ui.jarvis_tui import PLACEHOLDER, JarvisTui
from jarvis.ui.ui_sources import UiSources
from jarvis.ui.worker_picker import WorkerPicker
from tests.contracts.samples import TS, TURN_RECORD
from tests.fakes.held_events import take_held

CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
SIZE = (130, 42)
IDLE = TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)
SENT = "Sent to K-1; it reads it at its next step, and its reply comes with this round's result."

KEPT = [
    WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=1, kind="call", text="Read /grant.md"),
    WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=2, kind="text",
                 text="The grant is due Friday."),
]


def worker(task_id: str = "K-1", ts: float = TS) -> WorkerEvent:
    return WorkerEvent(
        ts=ts, task_id=task_id, conversation_id=None, origin_turn_id=None, kind="research",
        status="running", effort="high", summary=f"{task_id} is reading", speech=None,
        detail=None, sources=[], priority=3, cost_usd=None, error=None, core="Core 1",
    )


def kept(task_id: str) -> list[WorkerStream]:
    return KEPT if task_id == "K-1" else []


async def settle(pilot: Pilot) -> None:
    """Lets the app process the messages queued before the call and those they post."""
    await pilot._wait_for_screen()
    await pilot._wait_for_screen()


async def relayout(pilot: Pilot) -> None:
    """Processes the messages and lays the screen out again after a view changed."""
    pilot.app.refresh()
    await pilot.app.screen.wait_for_refresh()
    await settle(pilot)


def drained(subscription: Subscription) -> list:
    return take_held(subscription)


def log_text(app: JarvisTui) -> list[str]:
    return [strip.text for strip in app.worker.query_one(RichLog).lines]


async def wait_for_log(pilot: Pilot, app: JarvisTui, text: str) -> None:
    """Returns once `text` appears in the worker view's log."""

    async def present() -> None:
        while text not in "".join(log_text(app)):
            await pilot.pause()

    await asyncio.wait_for(present(), 5)


@asynccontextmanager
async def running(
    message_worker: Callable[[str, str], Awaitable[str]] | None = None,
    feed: Callable[[str], list[WorkerStream]] | None = None,
    feed_size: int = 500,
) -> AsyncIterator[tuple[EventBus, JarvisTui, Pilot, Subscription, list]]:
    bus = EventBus(asyncio.get_running_loop())
    published = bus.subscribe(UserTextSubmitted, StopRequested)
    calls: list[tuple[str, str]] = []

    async def send(task_id: str, text: str) -> str:
        calls.append((task_id, text))
        return SENT

    sources = UiSources(
        turn=lambda: IDLE,
        human=lambda: None,
        running=lambda: [],
        clause=lambda: None,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: {},
        feed=feed or kept,
        feed_size=feed_size,
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor", message_worker=message_worker or send)
    async with app.run_test(size=SIZE) as pilot:
        app._poll()
        await settle(pilot)
        yield bus, app, pilot, published, calls


async def test_enter_on_the_highlighted_row_opens_the_view():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        app.show_view("work")
        await settle(pilot)
        app.query_one(WorkerPicker).focus()
        await pilot.press("down", "enter")
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "worker"
        assert app.worker.task_id == "K-1"
        assert app.focused is app.query_one(Input)


async def test_a_click_on_a_row_opens_the_view():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        app.show_view("work")
        await relayout(pilot)
        await pilot.click(WorkerPicker, offset=(4, 1))
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "worker"
        assert app.worker.task_id == "K-1"


async def test_a_double_click_opens_the_view_once():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        app.show_view("work")
        await relayout(pilot)
        await pilot.double_click(WorkerPicker, offset=(4, 1))
        await relayout(pilot)
        assert app.query_one(ContentSwitcher).current == "worker"
        assert app.worker.task_id == "K-1"
        lines = log_text(app)
        for text in ("Read /grant.md", "The grant is due Friday."):
            assert sum(text in line for line in lines) == 1


@pytest.mark.parametrize(
    "exit_", ["ctrl+t", "ctrl+b", "ctrl+w", "#tab-transcript", "escape", "#worker-back"]
)
async def test_a_worker_reopens_after_each_way_of_leaving_its_view(exit_: str):
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        app.show_view("work")
        await relayout(pilot)
        app.query_one(WorkerPicker).focus()
        await pilot.press("enter")
        await relayout(pilot)
        assert app.worker.task_id == "K-1"
        if exit_.startswith("#"):
            await pilot.click(exit_)
        else:
            await pilot.press(exit_)
        await relayout(pilot)
        assert app.worker.task_id is None
        if app.query_one(ContentSwitcher).current != "work":
            await pilot.press("ctrl+w")
            await relayout(pilot)
        app.query_one(WorkerPicker).focus()
        await pilot.press("enter")
        await relayout(pilot)
        assert app.query_one(ContentSwitcher).current == "worker"
        assert app.worker.task_id == "K-1"


async def test_escape_returns_to_the_work_pane():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        await pilot.press("escape")
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "work"
        assert app.focused is app.query_one(WorkerPicker)
        assert app.worker.task_id is None


async def test_the_back_button_returns_to_the_work_pane():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await relayout(pilot)
        await pilot.click("#worker-back")
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "work"
        assert app.worker.task_id is None


async def test_the_view_shows_the_kept_entries_and_then_each_new_one_once():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        bus.publish(WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=2, kind="text",
                                 text="The grant is due Friday."))
        bus.publish(WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=3, kind="call",
                                 text="Grep budget in /grant"))
        bus.publish(WorkerStream(ts=TS, task_id="K-2", core="Core 1", seq=1, kind="call",
                                 text="Read /other.md"))
        await relayout(pilot)
        lines = log_text(app)
        for text in ("Read /grant.md", "The grant is due Friday.", "Grep budget in /grant"):
            assert sum(text in line for line in lines) == 1
        assert "Read /other.md" not in "".join(lines)


async def test_typed_text_goes_to_the_worker_and_its_line_shows():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        await pilot.press(*"use the 2024 figures", "enter")
        await asyncio.wait_for(wait_for_log(pilot, app, SENT), 5)
        assert calls == [("K-1", "use the 2024 figures")]
        text = "".join(log_text(app))
        assert "you: use the 2024 figures" in text
        assert SENT in text
        assert drained(published) == []


async def test_a_failing_send_shows_its_line_and_the_screen_stays():
    async def failing(task_id: str, text: str) -> str:
        raise RuntimeError("closed")

    async with running(message_worker=failing) as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        await pilot.press(*"hi", "enter")
        await asyncio.wait_for(wait_for_log(pilot, app, "Sending to K-1 failed: closed"), 5)
        await pilot.press("ctrl+t")
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "transcript"


async def test_an_empty_line_in_the_view_stops_speech():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        await pilot.press("enter")
        await settle(pilot)
        events = drained(published)
        assert len(events) == 1
        assert isinstance(events[0], StopRequested) and events[0].source == "key"
        assert app.query_one(ContentSwitcher).current == "worker"


async def test_the_arrows_move_the_cursor_in_the_view():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        await pilot.press(*"abc")
        await pilot.press("left")
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "worker"
        assert app.query_one(Input).cursor_position == 2


async def test_an_arrow_on_an_empty_input_keeps_the_view():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        await pilot.press("left")
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "worker"
        assert app.query_one(Input).value == ""


async def test_the_log_keeps_the_feed_size_in_lines():
    async with running(feed_size=5) as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        for seq in range(3, 11):
            bus.publish(WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=seq, kind="text",
                                     text=f"entry {seq}"))
        await relayout(pilot)
        await wait_for_log(pilot, app, "entry 10")
        assert len(app.worker.query_one(RichLog).lines) <= 5
        assert "entry 10" in "".join(log_text(app))


async def test_the_placeholder_names_the_core():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        field = app.query_one(Input)
        assert field.placeholder == "message Core 1 · it reads it at its next step · esc back"
        await pilot.press("escape")
        await settle(pilot)
        assert field.placeholder == PLACEHOLDER


async def test_keys_and_timers_run_while_the_view_is_open():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        fired = asyncio.Event()
        app.set_timer(0.05, fired.set)
        await asyncio.wait_for(fired.wait(), 5)
        bus.publish(TurnRecorded(ts=TS, record=TURN_RECORD.model_copy(
            update={"speaker": "user", "text": "hello while open"})))
        await settle(pilot)
        assert any("hello while open" in line for line in app.transcript.printed)
        await pilot.press("ctrl+d")
        await settle(pilot)
        assert app.quit_requested.is_set()


async def test_ctrl_t_leaves_the_view_for_the_transcript():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        await pilot.press("ctrl+t")
        await settle(pilot)
        assert app.query_one(ContentSwitcher).current == "transcript"


async def test_a_question_of_the_owner_round_shows_in_the_view():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1").model_copy(update={"by_owner": True}))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        bus.publish(WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=3, kind="question",
                                 text="Which grant folder holds the budget?"))
        await relayout(pilot)
        lines = log_text(app)
        hits = [line for line in lines
                if "asks" in line and "Which grant folder holds the budget?" in line]
        assert len(hits) == 1
