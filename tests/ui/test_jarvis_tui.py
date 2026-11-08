import asyncio
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import ContentSwitcher, Input, Static

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    StopRequested,
    TurnRecorded,
    TurnStateChanged,
    TurnView,
    UserTextSubmitted,
    VadFrame,
)
from jarvis.ui.die_captions import DieCaptions
from jarvis.ui.jarvis_tui import FUNCTION_VIEWS, VIEWS, JarvisTui
from jarvis.ui.transcript_printer import TranscriptPrinter
from jarvis.ui.ui_sources import UiSources
from tests.contracts.samples import HEARTBEAT_RECORD, TS, TURN_RECORD
from tests.ui.test_brain_reducer import partial, worker

CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
SIZE = (130, 42)
BUILT = Path(__file__).resolve().parents[2] / "research" / "ui_mockups" / "built"
LOOP_P99_MS = 7.7
FRAMES = 32
STAMP_S = 0.005


async def settle(pilot: Pilot) -> None:
    """Lets the app process the messages queued before the call and those they post."""
    await pilot._wait_for_screen()
    await pilot._wait_for_screen()


async def relayout(pilot: Pilot) -> None:
    """Processes the messages and lays the screen out again after a view changed."""
    pilot.app.refresh()
    await pilot.app.screen.wait_for_refresh()
    await settle(pilot)


def held(p_end: float | None = None) -> TurnView:
    return TurnView(state="idle", p_end=p_end, hold_reason="filler" if p_end else None,
                    held_since_ts=None)


IDLE = held()


@asynccontextmanager
async def running(
    clause: Callable[[], str | None] = lambda: None,
    turn: TurnView = IDLE,
    mute: Callable[[bool], Awaitable[None]] | None = None,
) -> AsyncIterator[tuple[EventBus, JarvisTui, Pilot, Subscription]]:
    bus = EventBus(asyncio.get_running_loop())
    published = bus.subscribe(UserTextSubmitted, StopRequested)
    sources = UiSources(
        turn=lambda: turn,
        human=lambda: None,
        running=lambda: [],
        spent_today=lambda: 0.42,
        clause=clause,
        connection_trouble=lambda: False,
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor", mute)
    async with app.run_test(size=SIZE) as pilot:
        app._poll()
        await relayout(pilot)
        yield bus, app, pilot, published


def current(app: JarvisTui) -> str | None:
    return app.query_one(ContentSwitcher).current


def drained(subscription: Subscription) -> list:
    events = []
    while not subscription._queue.empty():
        events.append(subscription._queue.get_nowait())
    return events


async def test_clicking_each_block_opens_its_view_and_ctrl_b_returns():
    async with running() as (_, app, pilot, _):
        for function, (col, row) in app.plate.geometry().anchor.items():
            await pilot.click("#plate", offset=(col, row))
            await settle(pilot)
            assert current(app) == FUNCTION_VIEWS[function]
            assert app.plate.selected == function
            assert app.focused is app.query_one(Input)
            await pilot.press("ctrl+b")
            await relayout(pilot)
            assert current(app) == "brain"


async def test_clicking_tabs_captions_and_the_spend_opens_views():
    async with running() as (_, app, pilot, _):
        for view in VIEWS:
            await pilot.click(f"#tab-{view}")
            await settle(pilot)
            assert current(app) == view
        await pilot.click("#tab-brain")
        await settle(pilot)
        captions = app.query(DieCaptions).first()
        row = next(r for r, f in captions._blocks.items() if f == "memory")
        await pilot.click(captions, offset=(3, row))
        await settle(pilot)
        assert current(app) == "memory"
        await pilot.click("#status")
        await settle(pilot)
        assert current(app) == "ledger"


async def test_keys_reach_every_view_and_back():
    async with running() as (_, app, pilot, _):
        await pilot.press("ctrl+t")
        assert current(app) == "transcript"
        await pilot.press("ctrl+l")
        assert current(app) == "ledger"
        await pilot.press("ctrl+b")
        seen = []
        for _ in VIEWS:
            await pilot.press("right")
            seen.append(current(app))
        assert seen == [*VIEWS[1:], "brain"]
        await pilot.press("left")
        assert current(app) == "ledger"
        await pilot.press("ctrl+b", "h", "left")
        assert current(app) == "brain"
        assert app.query_one(Input).cursor_position == 0


async def test_arrows_and_enter_on_the_plate_open_the_selected_block():
    async with running() as (_, app, pilot, _):
        await pilot.press("escape")
        await settle(pilot)
        assert app.focused is app.plate
        await pilot.press("down")
        await settle(pilot)
        assert app.plate.selected == "memory"
        await pilot.press("enter")
        await settle(pilot)
        assert current(app) == "memory"
        assert app.focused is app.query_one(Input)
        await pilot.press("ctrl+b")
        await relayout(pilot)
        await pilot.press("escape")
        await settle(pilot)
        await pilot.press("right")
        await settle(pilot)
        assert app.plate.selected == "self"
        await pilot.press("escape")
        await settle(pilot)
        assert app.focused is app.query_one(Input)


async def test_arrow_keys_reach_every_block():
    async with running() as (_, app, _, _):
        plate = app.plate
        seen, frontier = {"responder"}, ["responder"]
        while frontier:
            start = frontier.pop()
            for key in ("up", "down", "left", "right"):
                plate.selected = start
                plate.action_move(key)
                if plate.selected not in seen:
                    seen.add(plate.selected)
                    frontier.append(plate.selected)
        assert seen == set(app.plate.geometry().anchor)


async def test_the_input_line_publishes_under_every_view_and_ctrl_d_quits():
    async with running() as (_, app, pilot, published):
        for view in VIEWS:
            app.show_view(view)
            await pilot.press(*"hi", "enter")
        await pilot.press("enter")
        await settle(pilot)
        events = drained(published)
        assert [event.text for event in events[:-1]] == ["hi"] * len(VIEWS)
        assert isinstance(events[-1], StopRequested) and events[-1].source == "key"
        await pilot.press("ctrl+d")
        assert app.quit_requested.is_set()
        assert app.return_code is None


async def test_ctrl_c_requests_the_quit_and_the_closing_state_counts_the_passes():
    async with running() as (bus, app, pilot, _):
        app.show_view("ledger")
        await pilot.press("ctrl+c")
        assert app.quit_requested.is_set()
        bus.publish(MaintenanceFinished(ts=TS, role="lessons", job_id="J", summary="before",
                                        cost_usd=None))
        await settle(pilot)
        app.show_closing()
        bus.publish(MaintenanceFinished(ts=TS, role="sleep_agent", job_id="J", summary="2 gists",
                                        cost_usd=None))
        await settle(pilot)
        assert current(app) == "brain" and app.query_one(Input).disabled
        live = str(app.query_one("#live", Static).render())
        assert live == "  Saving the conversation · 1 passes done"
        assert str(app.query_one("#status", Static).render()).startswith("closing · ")
        assert app.return_code is None


async def test_the_transcript_pane_holds_the_printed_lines():
    printer = TranscriptPrinter()
    user = TurnRecorded(ts=TS, record=TURN_RECORD.model_copy(update={"speaker": "user"}))
    typed = TurnRecorded(ts=TS, record=TURN_RECORD.model_copy(update={"channel": "text"}))
    done = worker("done").model_copy(update={"detail": "Long form.", "sources": ["a.md"],
                                             "cost_usd": 0.42})
    events = [
        partial("U-1", "what is"),
        user,
        TurnRecorded(ts=TS, record=TURN_RECORD),
        typed,
        done,
        HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD),
        MaintenanceFinished(ts=TS, role="sleep_agent", job_id="J", summary="2 gists",
                            cost_usd=None),
    ]
    async with running() as (bus, app, pilot, _):
        for event in events:
            bus.publish(event)
        await settle(pilot)
        app.write("Knight calls it uncertainty.")
        await pilot.press(*"go on", "enter")
        await pilot.press("ctrl+t")
        expected = [line for line in map(printer.format, events) if line is not None]
        expected += ["Jarvis: Knight calls it uncertainty.", "> go on"]
        assert app.transcript.printed == expected
        assert current(app) == "transcript"


async def test_the_live_line_shows_the_partial_with_the_hold_and_then_the_clause():
    clauses: list[str | None] = [None]
    async with running(lambda: clauses[-1], held(0.31)) as (bus, app, pilot, _):
        live = app.query_one("#live", Static)
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="user_paused"))
        bus.publish(partial("U-1", "so what did Knight"))
        await settle(pilot)
        assert str(live.render()) == "  ... so what did Knight …listening"
        clauses.append("Knight calls it uncertainty.")
        bus.publish(TurnStateChanged(ts=TS, old="user_paused", new="answer_speaking"))
        await settle(pilot)
        app._poll()
        await settle(pilot)
        assert str(live.render()) == "  Jarvis: Knight calls it uncertainty."


def partial_of(clause: list[str]) -> Callable[[], str | None]:
    return lambda: clause[-1] if clause else None


async def show(name: str, bus: EventBus, app: JarvisTui, pilot: Pilot, clause: list[str]):
    if name == "listening":
        record = TURN_RECORD.model_copy(update={"t_end": time.time()})
        bus.publish(TurnRecorded(ts=TS, record=record))
        bus.publish(worker("running"))
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="user_speaking"))
        bus.publish(partial("U-1", "so what did Knight write about uncertainty that is n"))
        for k in range(40):
            rms = 0.003 + 0.08 * abs(math.sin(k * 0.55) * math.sin(k * 0.17))
            bus.publish(VadFrame(ts=TS, prob=0.9, rms=rms, muted=False))
        app.plate.select("ear")
    if name == "speaking":
        clause.append("Knight calls it uncertainty when no frequency exists to price it.")
        bus.publish(worker("running"))
        bus.publish(TurnStateChanged(ts=TS, old="user_thinking", new="answer_speaking"))
        app.plate.select("voice")
    await settle(pilot)
    app._poll()
    await settle(pilot)


async def test_screenshots_of_idle_listening_and_speaking():
    BUILT.mkdir(parents=True, exist_ok=True)
    for name in ("idle", "listening", "speaking"):
        clause: list[str] = []
        latest = partial_of(clause)
        async with running(latest, held(0.31)) as (bus, app, pilot, _):
            await show(name, bus, app, pilot, clause)
            path = app.save_screenshot(filename=f"soc_die_{name}.svg", path=str(BUILT))
        svg = Path(path).read_text()
        assert "PERFORMANCE" in svg and "P-CORES" in svg
    assert {p.name for p in BUILT.glob("soc_die_*.svg")} >= {
        "soc_die_idle.svg", "soc_die_listening.svg", "soc_die_speaking.svg"
    }


def status(app: JarvisTui) -> str:
    return str(app.query_one("#status", Static).render())


async def test_m_toggles_the_mute_from_every_view_in_voice_mode():
    calls: list[bool] = []

    async def mute(muted: bool):
        calls.append(muted)

    async with running(mute=mute) as (_, app, pilot, _):
        field = app.query_one(Input)
        assert not app.state.user_muted and not status(app).startswith("MUTED")
        assert "esc m mute" in str(app.query_one("#keys", Static).render())
        for view in VIEWS:
            app.show_view(view)
            field.focus()
            await pilot.press("escape", "m")
            await settle(pilot)
            assert app.focused is not field
            assert app.state.user_muted == (len(calls) % 2 == 1)
            assert status(app).startswith("MUTED") == app.state.user_muted
        assert calls == [True, False] * 3 + [True]
        assert field.value == ""


async def test_m_types_in_the_focused_input_line_in_voice_mode():
    calls: list[bool] = []

    async def mute(muted: bool):
        calls.append(muted)

    async with running(mute=mute) as (_, app, pilot, _):
        await pilot.press("m", "M")
        await settle(pilot)
        assert app.query_one(Input).value == "mM"
        assert calls == [] and not app.state.user_muted


async def test_m_types_in_text_mode():
    async with running() as (_, app, pilot, _):
        await pilot.press("m")
        await settle(pilot)
        assert app.query_one(Input).value == "m"
        assert not app.state.user_muted and not status(app).startswith("MUTED")
        assert "mute" not in str(app.query_one("#keys", Static).render())


async def test_screenshots_of_the_muted_ear_while_idle_and_on_the_transcript():
    BUILT.mkdir(parents=True, exist_ok=True)

    async def mute(muted: bool):
        pass

    async with running(mute=mute) as (bus, app, pilot, _):
        for k in range(40):
            bus.publish(VadFrame(ts=TS, prob=0.0, rms=0.02 + 0.001 * k, muted=True))
        await pilot.press("escape", "m")
        await settle(pilot)
        app._poll()
        await settle(pilot)
        brain = Path(app.save_screenshot(filename="muted_brain.svg", path=str(BUILT)))
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="user_speaking"))
        await settle(pilot)
        cell_fn = app.plate.geometry().cell_fn
        assert not [cell for cell in app.plate._overlay if cell_fn[cell[0]][cell[1]] == "ear"]
        await pilot.press("ctrl+t")
        await settle(pilot)
        pane = Path(app.save_screenshot(filename="muted_transcript.svg", path=str(BUILT)))
    plain = brain.read_text().replace("&#160;", " ")
    assert "MUTED" in plain and plain.count("ADC") == plain.count("AUDIO ADC")
    assert "microphone muted" in plain
    assert "MUTED" in pane.read_text()


async def max_lateness_ms(bus: EventBus, pilot: Pilot) -> float:
    """Returns the longest delay in ms a `STAMP_S` loop timer saw while the UI animates."""
    lags: list[float] = []

    async def stamp():
        due = time.perf_counter()
        while True:
            due += STAMP_S
            await asyncio.sleep(max(0.0, due - time.perf_counter()))
            lags.append(time.perf_counter() - due)

    probe = asyncio.create_task(stamp())
    try:
        for k in range(FRAMES):
            if k % 31 == 0:
                new = "answer_speaking" if k // 31 % 2 else "user_speaking"
                bus.publish(TurnStateChanged(ts=TS, old="idle", new=new))
            if k % 16 == 0:
                bus.publish(partial(f"U-{k // 31}", f"so what did Knight write {k}"))
            rms = 0.003 + 0.08 * abs(math.sin(k * 0.3))
            bus.publish(VadFrame(ts=TS, prob=0.9, rms=rms, muted=False))
            await pilot._wait_for_screen()
    finally:
        probe.cancel()
        await asyncio.gather(probe, return_exceptions=True)
    return max(lags) * 1000


@pytest.mark.perf
async def test_the_loop_stays_on_time_while_listening_and_speaking_animate():
    async with running(lambda: "Knight calls it uncertainty.", held(0.31)) as (bus, _, pilot, _):
        bus.publish(worker("running"))
        lateness = await max_lateness_ms(bus, pilot)
    print(f"loop lateness {lateness:.2f} ms over {FRAMES} frames")
    assert lateness < LOOP_P99_MS
