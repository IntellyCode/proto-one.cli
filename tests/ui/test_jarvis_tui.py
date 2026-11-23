import asyncio
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import pytest
from textual.pilot import Pilot
from textual.widgets import ContentSwitcher, Static

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    SpeakerLabelled,
    StopRequested,
    SystemStatus,
    TurnRecorded,
    TurnStateChanged,
    TurnView,
    UserTextSubmitted,
    VadFrame,
)
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.ui.jarvis_tui import FUNCTION_VIEWS, VIEWS, JarvisTui
from jarvis.ui.message_box import MessageBox
from jarvis.ui.transcript_printer import TranscriptPrinter
from jarvis.ui.ui_sources import UiSources
from tests.contracts.samples import HEARTBEAT_RECORD, SPEAKER_LABEL, TS, TURN_RECORD
from tests.fakes.held_events import take_held
from tests.ui.test_brain_reducer import partial, worker

CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
SIZE = (130, 42)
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


IDLE = TurnView(state="idle")


@asynccontextmanager
async def running(
    clause: Callable[[], str | None] = lambda: None,
    turn: TurnView = IDLE,
    mute: Callable[[bool], Awaitable[None]] | None = None,
    systems: dict[str, SystemStatus] | None = None,
) -> AsyncIterator[tuple[EventBus, JarvisTui, Pilot, Subscription]]:
    bus = EventBus(asyncio.get_running_loop())
    published = bus.subscribe(UserTextSubmitted, StopRequested)
    sources = UiSources(
        turn=lambda: turn,
        human=lambda: None,
        running=lambda: [],
        clause=clause,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: systems or {},
        feed=lambda task_id: [],
        feed_size=500,
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor", mute)
    async with app.run_test(size=SIZE) as pilot:
        app._poll()
        await relayout(pilot)
        yield bus, app, pilot, published


def current(app: JarvisTui) -> str | None:
    return app.query_one(ContentSwitcher).current


def drained(subscription: Subscription) -> list:
    return take_held(subscription)


async def test_clicking_each_block_opens_its_view_and_ctrl_b_returns():
    async with running() as (_, app, pilot, _):
        assert set(FUNCTION_VIEWS) == set(app.plate.geometry().anchor)
        first = {}
        for function, anchor in app.plate.geometry().anchor.items():
            first.setdefault(FUNCTION_VIEWS[function], (function, anchor))
        for function, (col, row) in first.values():
            await pilot.click("#plate", offset=(col, row))
            await settle(pilot)
            assert current(app) == FUNCTION_VIEWS[function]
            assert app.plate.selected == function
            assert app.focused is app.query_one(MessageBox)
            await pilot.press("ctrl+b")
            await relayout(pilot)
            assert current(app) == "brain"


async def test_keys_reach_every_view_and_back():
    async with running() as (_, app, pilot, _):
        await pilot.press("ctrl+t")
        assert current(app) == "transcript"
        await pilot.press("ctrl+w")
        assert current(app) == "work"
        await pilot.press("ctrl+b")
        seen = []
        for _ in VIEWS:
            await pilot.press("right")
            seen.append(current(app))
        assert seen == [*VIEWS[1:], "brain"]
        await pilot.press("left")
        assert current(app) == "work"
        await pilot.press("ctrl+b", "h", "left")
        assert current(app) == "brain"
        assert app.query_one(MessageBox).cursor_location == (0, 0)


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


async def test_the_message_box_grows_to_three_rows_and_submits_its_newlines():
    async with running() as (_, app, pilot, published):
        box = app.query_one(MessageBox)
        await pilot.press("a", "ctrl+j", "b", "shift+enter", "c")
        await relayout(pilot)
        assert box.size.height == 3
        await pilot.press("ctrl+j", "d", "ctrl+j", "e")
        await relayout(pilot)
        assert box.size.height == 3 and box.scroll_offset.y > 0
        await pilot.press("enter", "enter")
        await settle(pilot)
        events = drained(published)
        assert events[0].text == "a\nb\nc\nd\ne"
        assert isinstance(events[1], StopRequested) and events[1].source == "key"


async def test_ctrl_c_requests_the_quit_and_the_closing_state_shows_the_brain():
    async with running() as (_, app, pilot, _):
        app.show_view("work")
        await pilot.press("ctrl+c")
        assert app.quit_requested.is_set()
        app.show_closing()
        await settle(pilot)
        assert current(app) == "brain" and app.query_one(MessageBox).disabled
        assert status(app).endswith("closing") or "closing" in status(app)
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
        expected += ["Jarvis: Knight calls it uncertainty.", "You: > go on"]
        assert app.transcript.printed == expected
        assert current(app) == "transcript"


async def test_a_spoken_turn_shows_unknown_until_its_speaker_label_settles():
    record = TURN_RECORD.model_copy(
        update={"speaker": "user", "utterance_id": "U-1", "person_id": "owner"}
    )
    label = SPEAKER_LABEL.model_copy(update={"display": "Denis"})
    async with running() as (bus, app, pilot, _):
        bus.publish(TurnRecorded(ts=TS, record=record))
        await settle(pilot)
        assert app.transcript.printed[-1].startswith("Unknown: ")
        bus.publish(SpeakerLabelled(ts=TS, utterance_id="U-1", label=label))
        await settle(pilot)
        assert app.transcript.printed[-1].startswith("Denis: ")


async def test_the_live_text_shows_the_partial_and_then_the_clause_on_the_transcript_only():
    clauses: list[str | None] = [None]
    async with running(lambda: clauses[-1], IDLE) as (bus, app, pilot, _):
        live = app.query_one("#live", Static)
        assert not live.display
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="user_paused"))
        bus.publish(partial("U-1", "so what did Knight"))
        await settle(pilot)
        assert live.display and str(live.render()) == "Unknown     so what did Knight"
        assert not live.parent.display
        clauses.append("Knight calls it uncertainty.")
        bus.publish(TurnStateChanged(ts=TS, old="user_paused", new="answer_speaking"))
        await settle(pilot)
        app._poll()
        await settle(pilot)
        assert str(live.render()) == "Jarvis      Knight calls it uncertainty."


def status(app: JarvisTui) -> str:
    return str(app.query_one("#status", Static).render())


async def test_m_toggles_the_mute_from_every_view_in_voice_mode():
    calls: list[bool] = []

    async def mute(muted: bool):
        calls.append(muted)

    async with running(mute=mute) as (_, app, pilot, _):
        field = app.query_one(MessageBox)
        assert not app.state.user_muted and "MUTED" not in status(app)
        assert "esc m mute" in str(app.query_one("#keys", Static).render())
        for view in VIEWS:
            app.show_view(view)
            field.focus()
            await pilot.press("escape", "m")
            await settle(pilot)
            assert app.focused is not field
            assert app.state.user_muted == (len(calls) % 2 == 1)
            assert ("MUTED" in status(app)) == app.state.user_muted
        assert calls == [index % 2 == 0 for index in range(len(VIEWS))]
        assert field.value == ""


async def test_a_mute_toggle_request_toggles_the_mute_in_voice_mode():
    calls: list[bool] = []

    async def mute(muted: bool):
        calls.append(muted)

    async with running(mute=mute) as (bus, app, pilot, _):
        bus.publish(MuteToggleRequested(ts=TS))
        await settle(pilot)
        assert calls == [True] and app.state.user_muted


async def test_m_types_in_the_focused_input_line_in_voice_mode():
    calls: list[bool] = []

    async def mute(muted: bool):
        calls.append(muted)

    async with running(mute=mute) as (_, app, pilot, _):
        await pilot.press("m", "M")
        await settle(pilot)
        assert app.query_one(MessageBox).value == "mM"
        assert calls == [] and not app.state.user_muted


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
    async with running(lambda: "Knight calls it uncertainty.", IDLE) as (bus, _, pilot, _):
        bus.publish(worker("running"))
        lateness = await max_lateness_ms(bus, pilot)
    print(f"loop lateness {lateness:.2f} ms over {FRAMES} frames")
    assert lateness < LOOP_P99_MS


async def test_the_transcript_rewraps_to_the_new_width_on_resize():
    words = " ".join(f"word{k}" for k in range(60))
    async with running() as (bus, app, pilot, _):
        app.show_view("transcript")
        await relayout(pilot)
        await pilot.resize_terminal(60, 42)
        await relayout(pilot)
        app.transcript.add_turn("Jarvis", words)
        app.transcript.add(words)
        await relayout(pilot)
        await pilot.resize_terminal(160, 42)

        async def wide() -> None:
            while max((len(s.text.rstrip()) for s in app.transcript.lines), default=0) <= 100:
                await pilot.pause()

        await asyncio.wait_for(wide(), 5)
        widths = [len(strip.text.rstrip()) for strip in app.transcript.lines]
        assert max(widths) <= 160
        assert len(widths) < 8


async def test_the_transcript_follows_turns_that_arrive_between_partials():
    words = "so what did Knight write about the grant " * 4
    async with running() as (bus, app, pilot, _):
        app.show_view("transcript")
        await relayout(pilot)
        for k in range(60):
            app.transcript.add_turn("Jarvis", f"turn {k}")
        await relayout(pilot)
        transcript = app.transcript
        assert transcript.max_scroll_y - transcript.scroll_y <= 1
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="user_paused"))
        for k in range(1, 9):
            bus.publish(partial("U-1", words[: 20 * k]))
            await pilot.pause(0.03)
            transcript.add_turn("Jarvis", f"later {k}")
        await relayout(pilot)
        assert transcript.max_scroll_y - transcript.scroll_y <= 1
