import re

from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import Static

from jarvis.ui.transcript_view import LABEL_WIDTH, TranscriptView
from jarvis.ui.turn_block import STAMP_WIDTH
from tests.ui.test_jarvis_tui import relayout

LONG = "word " * 40


class Host(App[None]):
    """Mounts one transcript pane."""

    def compose(self) -> ComposeResult:
        """Yields the pane."""
        yield TranscriptView(id="transcript")


async def test_a_long_turn_wraps_under_its_words():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("Alex", LONG)
        view.add_turn("Angela", "short")
        await pilot.pause()
        rows = ["".join(segment.text for segment in strip).rstrip() for strip in view.lines]
    assert len(rows) > 3
    assert rows[0].startswith("Alex")
    assert all(len(row) <= 60 for row in rows)
    assert all(row.startswith(" " * LABEL_WIDTH) for row in rows[1 : len(rows) - 2])
    assert rows[-2] == ""
    assert rows[-1].startswith("Angela")
    assert view.printed[0].startswith("Alex: word")


async def test_relabel_redraws_every_line_of_a_corrected_turn():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("Guest 3", "first", "t1")
        view.add_turn("Jarvis", "reply", "t2")
        view.add_turn("Guest 3", "second", "t3")
        view.add("[task] note", dim=True)
        view.relabel(["t1", "t3"], "Alex")
        await pilot.pause()
    assert view.printed == ["Alex: first", "Jarvis: reply", "Alex: second", "[task] note"]


async def test_turns_of_one_speaker_under_five_seconds_apart_join_into_one_entry():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("Alex", "one", "t1", (0.0, 1.0))
        view.add_turn("Alex", "two", "t2", (3.0, 4.0))
        view.add_turn("Alex", "three", "t3", (11.0, 12.0))
        view.relabel(["t1"], "Guest 1")
        await pilot.pause()
    assert view.printed == ["Guest 1: one two", "Alex: three"]


class Stacked(App[None]):
    """Mounts a transcript pane above a pane that changes height."""

    def compose(self) -> ComposeResult:
        """Yields the pane and the live area."""
        with Vertical():
            yield TranscriptView(id="transcript")
            yield Static("", id="live")


async def fill(app: App[None], pilot, count: int = 30) -> TranscriptView:
    view = app.query_one(TranscriptView)
    for i in range(count):
        view.add_turn("Alex", f"turn {i}")
        await pilot.pause()
    await pilot._wait_for_screen()
    return view


async def test_the_pane_follows_turns_that_arrive_while_the_live_area_changes_height():
    app = Stacked()
    async with app.run_test(size=(60, 12)) as pilot:
        view = await fill(app, pilot)
        live = app.query_one("#live", Static)
        for k in range(6):
            live.update("\n".join(f"partial {j}" for j in range(1 + k % 3)))
            view.scroll_end(duration=0.15)
            await relayout(pilot)
            view.add_turn("Alex", f"during {k}")
        await pilot.wait_for_animation()
        await relayout(pilot)
        assert view.max_scroll_y - view.scroll_y <= 1


async def test_the_pane_keeps_the_tail_in_view_when_the_live_area_grows_and_shrinks():
    app = Stacked()
    async with app.run_test(size=(60, 12)) as pilot:
        view = await fill(app, pilot)
        live = app.query_one("#live", Static)
        for lines in (3, 1, 4, 0):
            live.update("\n".join(f"partial {j}" for j in range(lines)))
            await relayout(pilot)
            assert view.following
            assert view.max_scroll_y - view.scroll_y <= 1


async def test_the_pane_holds_its_place_after_scrolling_up():
    app = Host()
    async with app.run_test(size=(60, 12)) as pilot:
        view = await fill(app, pilot)
        view.scroll_to(y=3, animate=False, immediate=True)
        await pilot.pause()
        for i in range(5):
            view.add_turn("Alex", f"later {i}")
        await pilot.pause()
        assert view.scroll_y == 3
        assert not view.following


async def test_the_pane_resumes_following_at_the_bottom():
    app = Host()
    async with app.run_test(size=(60, 12)) as pilot:
        view = await fill(app, pilot)
        view.scroll_to(y=3, animate=False, immediate=True)
        await pilot.pause()
        view.add_turn("Alex", "while above")
        view.scroll_end(animate=False, immediate=True)
        await pilot.pause()
        view.add_turn("Alex", "after the return")
        await pilot.pause()
        await pilot.pause()
        assert view.following
        assert view.max_scroll_y - view.scroll_y <= 1


async def test_a_resize_keeps_the_place_above_the_bottom():
    app = Host()
    async with app.run_test(size=(60, 12)) as pilot:
        view = await fill(app, pilot)
        view.scroll_to(y=3, animate=False, immediate=True)
        await pilot.pause()
        await pilot.resize_terminal(50, 12)
        await pilot.pause()
        await pilot.pause()
        assert view.scroll_y == 3
        assert not view.following


async def test_a_resize_at_the_bottom_stays_at_the_bottom():
    app = Host()
    async with app.run_test(size=(60, 12)) as pilot:
        view = await fill(app, pilot)
        await pilot.resize_terminal(50, 12)
        await pilot.pause()
        await pilot.pause()
        assert view.max_scroll_y - view.scroll_y <= 1


async def test_a_provisional_turn_gives_way_in_place_to_the_recorded_turn():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("Jarvis", "before", "t0")
        view.add_provisional("U-1", "You", "what is ris")
        view.add("held note", dim=True)
        assert view.printed == ["Jarvis: before", "You: what is ris", "held note"]
        view.add_turn("You", "what is risk", "t1", (0.0, 1.0), "U-1")
        await pilot.pause()
        assert view.printed == ["Jarvis: before", "You: what is risk", "held note"]
        view.add_provisional("U-2", "You", "and")
        view.remove_provisional("U-2")
        await pilot.pause()
    assert view.printed == ["Jarvis: before", "You: what is risk", "held note"]


async def test_a_provisional_turn_turns_full_colour_on_receipt_and_dim_on_a_newer_one():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_provisional("U-1", "You", "what is ris")
        assert view._entries[view._provisional_index("U-1")][4] is False
        view.mark_received("U-1")
        assert view._entries[view._provisional_index("U-1")][4] is True
        view.add_provisional("U-1", "You", "what is risk")
        assert view._entries[view._provisional_index("U-1")][4] is False
        await pilot.pause()


async def test_a_tool_block_draws_on_one_line_and_opens_to_its_result():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("You", "draft a mail")
        view.add_tool("mail_draft", '{"to": "a@b.c"}', "draft saved")
        view.add_turn("Jarvis", "done")
        await pilot.pause()
        assert view.printed == [
            "You: draft a mail",
            '▸ mail_draft({"to": "a@b.c"})',
            "Jarvis: done",
        ]
        view.toggle_tool()
        await pilot.pause()
        assert view.printed == [
            "You: draft a mail",
            '▾ mail_draft({"to": "a@b.c"})',
            "draft saved",
            "Jarvis: done",
        ]
        view.toggle_tool()
        await pilot.pause()
    assert view.printed[1].startswith("▸ mail_draft")


async def test_set_tool_result_with_a_name_renames_the_block():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        number = view.add_tool("agent_start", "{}", "(running)")
        view.set_tool_result(number, "Core 1 runs", name="agent_start · Core 1")
        await pilot.pause()
        assert view.printed[-1] == "▸ agent_start · Core 1({})"


async def test_a_labelled_tool_row_draws_label_tool_and_time_on_one_row():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_tool("Bash", "ls", "ok", "Core 1", "09:41")
        view.add_tool("Read", "x", "ok")
        await pilot.pause()
        rows = [line.text.rstrip() for line in view.lines if line.text.strip()]
    assert rows[0].lstrip().startswith("Core 1") and "Bash" in rows[0]
    assert rows[0].endswith("09:41")
    assert "09:41" not in rows[1] and "Read" in rows[1]


async def test_an_unlabelled_tool_row_keeps_the_time_column_clear():
    for width in (60, 120):
        app = Host()
        async with app.run_test(size=(width, 20)) as pilot:
            view = app.query_one(TranscriptView)
            view.add_tool("note", "{}", "word " * 60)
            view.toggle_tool()
            await pilot.pause()
            rows = ["".join(segment.text for segment in strip) for strip in view.lines]
        assert len(rows) > 2 and "▾" in rows[0] and "note" in rows[0]
        assert all(row[-STAMP_WIDTH:].strip() == "" for row in rows), (width, rows)


async def test_a_long_tool_call_is_cut_to_one_line():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_tool("note", '{"text": "' + "x" * 200 + '"}', "ok")
        await pilot.pause()
        rows = ["".join(segment.text for segment in strip).rstrip() for strip in view.lines]
    assert len(rows) == 1 and "…" in rows[0] and len(rows[0]) <= 60


async def test_tab_moves_the_selection_and_enter_opens_that_block():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_tool("first", "{}", "one")
        view.add_tool("second", "{}", "two")
        view.focus()
        await pilot.press("shift+tab", "enter")
        await pilot.pause()
        assert view.printed == ["▾ first({})", "one", "▸ second({})"]
        await pilot.press("tab", "enter")
        await pilot.pause()
    assert view.printed == ["▾ first({})", "one", "▾ second({})", "two"]


async def test_a_click_toggles_the_block_under_it_alone():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_tool("first", "{}", "one")
        view.add_turn("Alex", "between")
        view.add_tool("second", "{}", "two")
        await pilot.pause()
        await pilot.click(TranscriptView, offset=(12, 0))
        await pilot.pause()
        assert view.printed == ["▾ first({})", "one", "Alex: between", "▸ second({})"]
        await pilot.click(TranscriptView, offset=(12, 0))
        await pilot.pause()
    assert view.printed[0] == "▸ first({})"


async def test_ctrl_o_opens_every_block_and_again_collapses_them_without_scrolling():
    app = Stacked()
    async with app.run_test(size=(60, 12)) as pilot:
        view = app.query_one(TranscriptView)
        for i in range(30):
            view.add_tool(f"tool{i}", "{}", "result")
            await pilot.pause()
        await pilot._wait_for_screen()
        view.scroll_to(y=3, animate=False, immediate=True)
        await pilot.pause()
        view.toggle_all_tools()
        await pilot.pause()
        await pilot.pause()
        assert view.printed.count("result") == 30 and view.scroll_y == 3
        view.toggle_all_tools()
        await pilot.pause()
        await pilot.pause()
        assert view.printed.count("result") == 0 and view.scroll_y == 3


async def test_a_blank_line_separates_speakers_and_the_first_tool_block_after_a_turn():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("You", "draft a mail")
        view.add_turn("You", "to Ben")
        view.add_tool("mail_draft", "{}", "saved")
        view.add_tool("mail_send", "{}", "staged")
        view.add_turn("Jarvis", "done")
        view.add_turn("Jarvis", "really")
        await pilot.pause()
        rows = [" ".join(line.text.split()) for line in view.lines]
    rows = [re.sub(r" \d\d:\d\d$", "", row) for row in rows]
    assert rows == [
        "You draft a mail",
        "",
        "You to Ben",
        "▸ ✓ mail_draft ·",
        "▸ ✓ mail_send ·",
        "",
        "Jarvis done",
        "",
        "Jarvis really",
    ]


async def test_a_reply_entry_grows_in_place_and_gives_way_to_the_recorded_turn():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("You", "hello", "t0")
        view.show_reply("U-9", "Jarvis", "Hello")
        view.show_reply("U-9", "Jarvis", "Hello there.")
        await pilot.pause()
        assert view.printed == ["You: hello", "Jarvis: Hello there."]
        view.remove_provisional()
        assert view.printed == ["You: hello", "Jarvis: Hello there."]
        view.add_turn("Jarvis", "Hello there. Fine?", "t1", None, "U-9")
        await pilot.pause()
        assert view.printed == ["You: hello", "Jarvis: Hello there. Fine?"]


async def test_the_pane_follows_a_reply_entry_that_grows_while_following():
    app = Stacked()
    async with app.run_test(size=(60, 12)) as pilot:
        view = await fill(app, pilot)
        for k in range(1, 6):
            view.show_reply("U-9", "Jarvis", " ".join(["a long spoken line"] * k * 3))
            await relayout(pilot)
            assert view.following
            assert view.max_scroll_y - view.scroll_y <= 1
