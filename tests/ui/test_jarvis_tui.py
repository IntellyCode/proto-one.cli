import asyncio
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from textual.pilot import Pilot
from textual.widgets import ContentSwitcher, Static

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    ClauseStarted,
    ExchangeRecorded,
    MindActivity,
    PlaybackChanged,
    StopRequested,
    SystemStatus,
    ToolAnswered,
    ToolCalled,
    ToolRowsDropped,
    TurnRecorded,
    TurnStateChanged,
    TurnView,
    UserTextSubmitted,
    VadFrame,
)
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.ui.jarvis_tui import FUNCTION_VIEWS, VIEWS, JarvisTui
from jarvis.ui.message_box import MessageBox
from jarvis.ui.ui_sources import UiSources
from tests.contracts.samples import TS, TURN_RECORD
from tests.fakes.held_events import take_held
from tests.ui.test_brain_reducer import partial

CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
SIZE = (130, 42)
LOOP_P99_MS = 7.7
FRAMES = 32
STAMP_S = 0.005


async def settle(pilot: Pilot) -> None:
    """Lets the app process the messages queued before the call and those they post."""
    await pilot._wait_for_screen()
    await pilot._wait_for_screen()


UNTIL_S = 5.0


async def until(condition: Callable[[], bool]) -> None:
    """Yields to the event loop until `condition` holds, for at most `UNTIL_S` seconds."""
    deadline = time.monotonic() + UNTIL_S
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0)


LAYOUT_PASSES = 50


async def relayout(pilot: Pilot) -> None:
    """Processes the messages and lays the screen out again until the regions stop changing."""
    last, stable = None, 0
    for _ in range(LAYOUT_PASSES):
        pilot.app.refresh()
        await pilot.app.screen.wait_for_refresh()
        await settle(pilot)
        regions = tuple(widget.region for widget in pilot.app.screen.walk_children())
        stable = stable + 1 if regions == last else 0
        last = regions
        if stable == 2:
            return


IDLE = TurnView(state="idle")


@asynccontextmanager
async def running(
    clause: Callable[[], str | None] = lambda: None,
    turn: TurnView = IDLE,
    mute: Callable[[bool], Awaitable[None]] | None = None,
    systems: dict[str, SystemStatus] | None = None,
    first: str = "brain",
) -> AsyncIterator[tuple[EventBus, JarvisTui, Pilot, Subscription]]:
    bus = EventBus(asyncio.get_running_loop())
    published = bus.subscribe(UserTextSubmitted, StopRequested)
    sources = UiSources(
        turn=lambda: turn,
        clause=clause,
        connection_trouble=lambda: False,
        playing=lambda: False,
        chars_per_s=15.5,
        systems=lambda: systems or {},
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor", mute)
    async with app.run_test(size=SIZE) as pilot:
        app._poll()
        app.show_view(first)
        await relayout(pilot)
        yield bus, app, pilot, published


def current(app: JarvisTui) -> str | None:
    return app.query_one(ContentSwitcher).current


def drained(subscription: Subscription) -> list:
    return take_held(subscription)


async def test_clicking_each_block_opens_its_view_and_ctrl_b_returns():
    async with running() as (_, app, pilot, _):
        assert set(FUNCTION_VIEWS) <= set(app.plate.geometry().anchor)
        first = {}
        for function, anchor in app.plate.geometry().anchor.items():
            first.setdefault(FUNCTION_VIEWS.get(function, "brain"), (function, anchor))
        for function, (col, row) in first.values():
            await pilot.click("#plate", offset=(col, row))
            await settle(pilot)
            assert current(app) == FUNCTION_VIEWS.get(function, "brain")
            assert app.plate.selected == function
            assert app.focused is app.query_one(MessageBox)
            await pilot.press("ctrl+b")
            await relayout(pilot)
            assert current(app) == "brain"


async def test_keys_reach_every_view_and_back():
    async with running() as (_, app, pilot, _):
        await pilot.press("ctrl+t")
        assert current(app) == "transcript"
        await pilot.press("ctrl+b")
        seen = []
        for _ in VIEWS:
            await pilot.press("right")
            seen.append(current(app))
            await pilot.press("escape") if current(app) == "tasks" else None
        assert seen == [*VIEWS[1:], "brain"]
        await pilot.press("left")
        assert current(app) == "tasks"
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
        app.show_view("transcript")
        await pilot.press("ctrl+c")
        assert app.quit_requested.is_set()
        app.show_closing()
        await settle(pilot)
        assert current(app) == "brain" and app.query_one(MessageBox).disabled
        assert status(app).endswith("closing") or "closing" in status(app)
        assert app.return_code is None


async def test_the_live_text_shows_the_partial_and_in_text_mode_the_clause():
    clauses: list[str | None] = [None]
    async with running(lambda: clauses[-1], IDLE) as (bus, app, pilot, _):
        live = app.query_one("#live", Static)
        assert not live.display
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="user_paused"))
        bus.publish(partial("U-1", "so what did Knight"))
        await settle(pilot)
        assert live.display and str(live.render()) == "You         so what did Knight"
        assert not live.parent.display
        clauses.append("Knight calls it uncertainty.")
        bus.publish(TurnStateChanged(ts=TS, old="user_paused", new="answer_speaking"))
        await settle(pilot)
        app._poll()
        await settle(pilot)
        assert app.state.clause == "Knight calls it uncertainty."
        assert "Jarvis" not in str(live.render())
        bus.publish(PlaybackChanged(ts=TS, playing=True, utterance_id="U-9", typed=True))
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


async def test_the_live_line_starts_at_the_same_columns_as_a_recorded_turn():
    async with running(first="transcript") as (bus, app, pilot, _):
        await pilot.resize_terminal(220, 42)
        await relayout(pilot)
        app.transcript.add_turn("You", "recorded words")
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="user_paused"))
        bus.publish(partial("U-1", "live words"))
        await settle(pilot)
        await relayout(pilot)
        row = next(line.text for line in app.transcript.lines if "You" in line.text)
        live = app.query_one("#live", Static)
        left = live.styles.padding.left
        text = str(live.render())
        assert left > 0
        assert live.region.x - app.transcript.region.x + left == row.index("You")
        assert live.region.x - app.transcript.region.x + left + text.index("live") - text.index(
            "You"
        ) == row.index("recorded")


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
            await until(lambda k=k: app.state.partials.get("U-1") == words[: 20 * k])
            transcript.add_turn("Jarvis", f"later {k}")
        await relayout(pilot)
        assert transcript.max_scroll_y - transcript.scroll_y <= 1


def rows(app) -> str:
    return "\n".join(line.text for line in app.transcript.lines)


async def test_a_failed_tool_answer_turns_the_one_row_into_a_cross():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(ToolCalled(ts=TS, call_id="k1", name="note", args="{}"))
        bus.publish(ToolAnswered(ts=TS, call_id="k1", result="disk full", failed=True))
        await settle(pilot)
        assert rows(app).count("note") == 1
        assert "✕ note" in rows(app)


async def test_a_dropped_reply_takes_its_tool_rows_out_of_the_transcript():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(ToolCalled(ts=TS, call_id="k1", name="note", args="{}"))
        bus.publish(ToolCalled(ts=TS, call_id="k2", name="look", args="{}"))
        await settle(pilot)
        bus.publish(ToolRowsDropped(ts=TS, call_ids=["k1"]))
        bus.publish(ToolAnswered(ts=TS, call_id="k1", result="late", failed=False))
        await settle(pilot)
        assert "note" not in rows(app)
        assert "look" in rows(app)


async def test_the_transcript_opens_first_with_labelled_turns_a_tool_block_and_the_prompt():
    async with running(first="transcript") as (bus, app, pilot, _):
        assert current(app) == "transcript"
        assert str(app.query_one("#caret", Static).render()) == "❯"
        assert app.focused is app.query_one(MessageBox)
        await pilot.press(*"hi", "enter")
        bus.publish(ToolCalled(ts=TS, call_id="k1", name="note", args='{"text": "milk"}'))
        await settle(pilot)
        assert app.transcript.printed == ["You: hi", "Jarvis:", '▸ note({"text": "milk"})']
        assert "● note" in rows(app) and "✓" not in rows(app)
        bus.publish(ToolAnswered(ts=TS, call_id="k1", result="saved", failed=False))
        bus.publish(
            ExchangeRecorded(
                ts=TS,
                conversation_id="c",
                turn_id="t",
                lines=['[Action]: note({"text": "milk"}) -> saved'],
            )
        )
        await settle(pilot)
        assert "✓ note" in rows(app) and "●" not in rows(app)
        app.write("Noted.")
        await settle(pilot)
        assert app.transcript.printed == [
            "You: hi", "Jarvis:", '▸ note({"text": "milk"})', "Jarvis: Noted.",
        ]
        await pilot.press("ctrl+o")
        await settle(pilot)
        assert app.transcript.printed[2:4] == ['▾ note({"text": "milk"})', "saved"]
        await pilot.press("ctrl+o")
        await settle(pilot)
        assert app.transcript.printed[2] == '▸ note({"text": "milk"})'


async def test_the_brain_view_comes_first_and_shows_the_parts_that_remain():
    async with running() as (_, app, pilot, _):
        assert VIEWS == ["brain", "transcript", "tasks"] and current(app) == "brain"
        assert set(app.plate.geometry().anchor) == {
            "responder", "hands", "memory", "self", "ear", "voice", "sleep",
        }


def spoken(speaker: str, text: str, turn_id: str) -> TurnRecorded:
    record = TURN_RECORD.model_copy(update={"speaker": speaker, "text": text, "turn_id": turn_id})
    return TurnRecorded(ts=TS, record=record)


async def test_a_generation_that_starts_with_a_tool_call_fills_its_own_jarvis_block():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(spoken("assistant", "One minute, the meat.", "t1"))
        await settle(pilot)
        bus.publish(MindActivity(ts=TS, generating=True, tool=False))
        bus.publish(ToolCalled(ts=TS, call_id="k1", name="drop_intention", args="{}"))
        bus.publish(ToolAnswered(ts=TS, call_id="k1", result="dropped", failed=False))
        bus.publish(ToolCalled(ts=TS, call_id="k2", name="drop_intention", args="{}"))
        bus.publish(ToolAnswered(ts=TS, call_id="k2", result="dropped", failed=False))
        bus.publish(spoken("assistant", "Denis, take the meat off the stove.", "t2"))
        await settle(pilot)
        assert app.transcript.printed == [
            "Jarvis: One minute, the meat.",
            "Jarvis:",
            "▸ drop_intention({})",
            "▸ drop_intention({})",
            "Denis, take the meat off the stove.",
        ]


async def test_a_generation_whose_text_comes_first_keeps_its_rows_under_that_turn():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(MindActivity(ts=TS, generating=True, tool=False))
        bus.publish(spoken("assistant", "Hi.", "t1"))
        bus.publish(ToolCalled(ts=TS, call_id="k1", name="note", args="{}"))
        await settle(pilot)
        assert app.transcript.printed == ["Jarvis: Hi.", "▸ note({})"]


async def test_a_pending_jarvis_block_fills_under_the_owner_turn_that_precedes_it():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(spoken("user", "Remind me.", "t0"))
        await settle(pilot)
        bus.publish(MindActivity(ts=TS, generating=True, tool=False))
        bus.publish(ToolCalled(ts=TS, call_id="k1", name="note", args="{}"))
        bus.publish(spoken("assistant", "Done.", "t1"))
        await settle(pilot)
        assert app.transcript.printed[1:] == ["Jarvis:", "▸ note({})", "Done."]


def clause(utterance_id: str, index: int, text: str) -> ClauseStarted:
    return ClauseStarted(
        ts=TS, utterance_id=utterance_id, clause_id=f"{utterance_id}-{index}", text=text,
        seconds=1e-9,
    )


async def test_the_first_clause_adds_a_jarvis_entry_that_each_clause_extends():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(spoken("user", "Hi.", "t0"))
        bus.publish(clause("U-9", 0, "Hello there."))
        await settle(pilot)
        assert app.transcript.printed == ["You: Hi.", "Jarvis: Hello there."]
        bus.publish(clause("U-9", 1, "How are you?"))
        await settle(pilot)
        assert app.transcript.printed == ["You: Hi.", "Jarvis: Hello there. How are you?"]


async def test_speech_before_a_tool_call_keeps_its_jarvis_label_and_the_tool_row_follows_it():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(spoken("user", "Open my calendar.", "t0"))
        bus.publish(MindActivity(ts=TS, generating=True, tool=False))
        bus.publish(clause("U-9", 0, "Checking."))
        await settle(pilot)
        bus.publish(ToolCalled(ts=TS, call_id="k1", name="note", args="{}"))
        await settle(pilot)
        await pilot.pause(0.3)
        assert app.transcript.printed == [
            "You: Open my calendar.",
            "Jarvis: Checking.",
            "▸ note({})",
        ]
        bus.publish(spoken("assistant", "Checking. Opened.", "t1"))
        await settle(pilot)
        assert app.transcript.printed == [
            "You: Open my calendar.",
            "Jarvis: Checking. Opened.",
            "▸ note({})",
        ]


async def test_the_recorded_assistant_turn_replaces_the_entry_in_place():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(spoken("user", "Hi.", "t0"))
        bus.publish(clause("U-9", 0, "Hello there."))
        await settle(pilot)
        bus.publish(spoken("assistant", "Hello there. How are you?", "t1"))
        await settle(pilot)
        assert app.transcript.printed == ["You: Hi.", "Jarvis: Hello there. How are you?"]
        bus.publish(clause("U-10", 0, "Fine."))
        await settle(pilot)
        assert app.transcript.printed[-1] == "Jarvis: Fine."


async def test_one_assistant_turn_over_two_utterances_replaces_both_reply_entries():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(spoken("user", "Hi.", "t0"))
        bus.publish(clause("U-9", 0, "Hello there."))
        await settle(pilot)
        bus.publish(clause("U-10", 0, "Sorry."))
        await settle(pilot)
        bus.publish(spoken("assistant", "Hello there. Sorry.", "t1"))
        await settle(pilot)
        assert app.transcript.printed[-1] == "Jarvis: Hello there. Sorry."
        assert [p for p in app.transcript.printed if "Hello there" in p] == [
            "Jarvis: Hello there. Sorry."
        ]


async def test_a_user_turn_recorded_while_jarvis_speaks_leaves_his_entry_in_place():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(clause("U-9", 0, "Hello there."))
        bus.publish(spoken("user", "Wait.", "t0"))
        await settle(pilot)
        assert app.transcript.printed == ["Jarvis: Hello there.", "You: Wait."]


async def test_the_live_text_holds_the_owner_s_partial_while_jarvis_speaks():
    async with running(first="transcript") as (bus, app, pilot, _):
        live = app.query_one("#live", Static)
        bus.publish(clause("U-9", 0, "Hello there."))
        await settle(pilot)
        assert not live.display
        bus.publish(TurnStateChanged(ts=TS, old="answer_speaking", new="user_speaking"))
        bus.publish(partial("U-10", "wait a"))
        await settle(pilot)
        assert str(live.render()) == "You         wait a"
        assert app.transcript.printed == ["Jarvis: Hello there."]


async def test_a_typed_reply_keeps_the_written_entry_and_adds_no_provisional_one():
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(PlaybackChanged(ts=TS, playing=True, utterance_id="U-9", typed=True))
        bus.publish(clause("U-9", 0, "Hello there."))
        await settle(pilot)
        assert app.transcript.printed == []


async def test_the_live_reply_lays_out_its_paragraphs_as_the_recorded_turn_does():
    recorded = "Long ago.\n\nThere lived a keeper.\n\nHe was careful."
    async with running(first="transcript") as (bus, app, pilot, _):
        bus.publish(spoken("user", "Hi.", "t0"))
        bus.publish(clause("U-9", 0, "Long ago.\n\n"))
        await settle(pilot)
        live = [line.text.rstrip() for line in app.transcript.lines]
        assert app.transcript.printed[-1] == "Jarvis: Long ago."
        bus.publish(clause("U-9", 1, "There lived a keeper.\n\n"))
        bus.publish(clause("U-9", 2, "He was careful."))
        await settle(pilot)
        await until(lambda: app.transcript.printed[-1].endswith("He was careful."))
        assert app.transcript.printed[-1] == f"Jarvis: {recorded}"
        live = [line.text.rstrip() for line in app.transcript.lines]
        bus.publish(spoken("assistant", recorded, "t1"))
        await settle(pilot)
        assert app.transcript.printed[-1] == f"Jarvis: {recorded}"
        assert [line.text.rstrip() for line in app.transcript.lines][-len(live):] == live
        assert "" in live[-4:-1]
