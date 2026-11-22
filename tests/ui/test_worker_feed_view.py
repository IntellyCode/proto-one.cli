import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import pytest
from textual.pilot import Pilot
from textual.widgets import ContentSwitcher, RichLog

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    StopRequested,
    TurnView,
    UserTextSubmitted,
    WorkerEvent,
    WorkerStream,
)
from jarvis.ui.following_log import FollowingLog
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.message_box import MessageBox
from jarvis.ui.ui_sources import UiSources
from jarvis.ui.worker_picker import WorkerPicker
from tests.contracts.samples import TS
from tests.fakes.held_events import take_held

CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
SIZE = (130, 42)
IDLE = TurnView(state="idle")
SENT = "Sent to K-1; it reads it at its next step, and its reply comes with this round's result."

KEPT = [
    WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=1, kind="call", text="Read /grant.md"),
    WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=2, kind="text",
                 text="The grant is due Friday."),
]


def worker(task_id: str = "K-1", ts: float = TS) -> WorkerEvent:
    return WorkerEvent(
        ts=ts, task_id=task_id, conversation_id=None, origin_turn_id=None,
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


async def wait_until(pilot: Pilot, condition: Callable[[], bool]) -> None:
    """Returns once `condition` holds, after at most 5 s."""

    async def holds() -> None:
        while not condition():
            await pilot.pause()

    await asyncio.wait_for(holds(), 5)


@asynccontextmanager
async def running() -> AsyncIterator[tuple[EventBus, JarvisTui, Pilot, Subscription, list]]:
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
        feed=kept,
        feed_size=500,
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor", message_worker=send)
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
        assert app.focused is app.query_one(MessageBox)


@pytest.mark.parametrize("exit_", ["ctrl+t", "escape", "#worker-back"])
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
                                 text="Glob /other.md"))
        await relayout(pilot)
        lines = log_text(app)
        for text in ("Read", "The grant is due Friday.", "Grep"):
            assert sum(text in line for line in lines) == 1
        assert "/grant" not in "".join(lines)
        assert "Glob" not in "".join(lines)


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
        assert "You" in text and "use the 2024 figures" in text
        assert SENT in text
        assert drained(published) == []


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
                if "Jarvis" in line and "Which grant folder holds the budget?" in line]
        assert len(hits) == 1


def stream(seq: int, kind: str, text: str, agent: str | None = None) -> WorkerStream:
    return WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=seq, kind=kind, text=text,
                        agent=agent)


async def test_a_sub_agent_nests_under_its_worker_and_opens_from_the_agent_line():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        bus.publish(stream(3, "agent", "check the dates", "a1"))
        bus.publish(stream(4, "call", "Grep deadline in /grant", "a1"))
        bus.publish(stream(5, "text", "Friday it is.", "a1"))
        await relayout(pilot)
        lines = "".join(log_text(app))
        assert "Agent · check the dates" in lines
        assert "Grep" not in lines and "Friday it is." not in lines
        assert app.worker.query_one("#worker-agents").display
        await pilot.press("down", "enter")
        await relayout(pilot)
        lines = "".join(log_text(app))
        assert app.worker.agent == "a1"
        assert "Grep" in lines and "Friday it is." in lines
        assert "The grant is due Friday." not in lines
        await pilot.press("escape")
        await relayout(pilot)
        assert app.worker.agent is None
        assert app.worker.task_id == "K-1"
        assert "The grant is due Friday." in "".join(log_text(app))


async def test_a_line_typed_with_a_sub_agent_open_goes_to_the_worker_addressed_to_it():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        bus.publish(stream(3, "agent", "check the dates", "a1"))
        await relayout(pilot)
        await pilot.press("down", "enter")
        await relayout(pilot)
        await pilot.press(*"use 2024", "enter")
        await asyncio.wait_for(wait_for_log(pilot, app, SENT), 5)
        assert calls == [("K-1", 'For your sub-agent "check the dates": use 2024')]


async def test_clicking_an_agent_line_entry_opens_its_log():
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        app.open_worker("K-1")
        await settle(pilot)
        bus.publish(stream(3, "agent", "check the dates", "a1"))
        bus.publish(stream(5, "text", "Friday it is.", "a1"))
        await wait_until(pilot, lambda: len(app.worker._spans) == 2)
        await relayout(pilot)
        await pilot.click("#worker-agents", offset=(8 + 2 + 6 + 3 + 4, 0))
        await wait_until(pilot, lambda: app.worker.agent == "a1")
        await wait_for_log(pilot, app, "Friday it is.")
        await pilot.click("#worker-agents", offset=(10, 0))
        await wait_until(pilot, lambda: app.worker.agent is None)


async def test_the_worker_log_rewraps_to_the_new_width_on_resize():
    long = " ".join(f"word{k}" for k in range(60))
    async with running() as (bus, app, pilot, published, calls):
        bus.publish(worker("K-1"))
        await settle(pilot)
        await pilot.resize_terminal(60, 42)
        await relayout(pilot)
        app.open_worker("K-1")
        await relayout(pilot)
        app.worker.note(long)
        await relayout(pilot)
        await pilot.resize_terminal(160, 42)

        async def wide() -> None:
            while max((len(line.rstrip()) for line in log_text(app)), default=0) <= 100:
                await pilot.pause()

        await asyncio.wait_for(wide(), 5)
        assert max(len(line.rstrip()) for line in log_text(app)) <= 160


async def open_log(pilot: Pilot, app: JarvisTui, bus: EventBus) -> FollowingLog:
    bus.publish(worker("K-1"))
    await settle(pilot)
    app.open_worker("K-1")
    await relayout(pilot)
    return app.worker.query_one(FollowingLog)


async def test_consecutive_tool_calls_share_one_line_showing_the_latest():
    async with running() as (bus, app, pilot, published, calls):
        await open_log(pilot, app, bus)
        for seq, tool in enumerate(["Grep", "Glob", "Edit"], start=3):
            app.worker.add(stream(seq, "call", tool))
            await relayout(pilot)
        tools = [line.strip() for line in log_text(app) if line.strip() in {"Grep", "Glob", "Edit"}]
        assert tools == ["Edit"]


async def test_a_text_block_starts_a_new_entry_and_the_next_tool_opens_a_new_line():
    async with running() as (bus, app, pilot, published, calls):
        await open_log(pilot, app, bus)
        app.worker.add(stream(3, "call", "Grep"))
        app.worker.add(stream(4, "call", "Edit"))
        app.worker.add(stream(5, "text", "Found it."))
        app.worker.add(stream(6, "call", "Bash"))
        app.worker.add(stream(7, "call", "Write"))
        await relayout(pilot)
        lines = [line.strip() for line in log_text(app)]
        assert [line for line in lines if line in {"Grep", "Edit", "Bash", "Write"}] == [
            "Edit", "Write"
        ]
        assert any("Found it." in line for line in lines)


async def test_the_log_follows_new_entries_and_holds_its_place_after_a_scroll_up():
    async with running() as (bus, app, pilot, published, calls):
        log = await open_log(pilot, app, bus)
        for seq in range(3, 83):
            app.worker.add(stream(seq, "text", f"line {seq}"))
        await relayout(pilot)
        assert log.max_scroll_y > 0 and log.max_scroll_y - log.scroll_y <= 1
        log.scroll_to(y=3, animate=False, immediate=True)
        await relayout(pilot)
        for seq in range(83, 93):
            app.worker.add(stream(seq, "text", f"line {seq}"))
        app.worker.add(stream(93, "call", "Read"))
        app.worker.add(stream(94, "call", "Edit"))
        await relayout(pilot)
        assert log.scroll_y == 3
        log.scroll_end(animate=False, immediate=True)
        await relayout(pilot)
        app.worker.add(stream(95, "text", "after the return"))
        await relayout(pilot)
        assert log.max_scroll_y - log.scroll_y <= 1
