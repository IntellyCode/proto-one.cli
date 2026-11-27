import time

from textual.pilot import Pilot

from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.palette import BG, INK_FAINT
from tests.ui.test_agent_ui import FakeAgents, alpha_beta, entry, running
from tests.ui.test_jarvis_tui import relayout

PARAGRAPH = " ".join(f"word{k}" for k in range(80))


class FakeClipboard:
    """Collects the texts put on it."""

    def __init__(self) -> None:
        self.texts: list[str] = []

    def put(self, text: str) -> None:
        """Records `text`."""
        self.texts.append(text)


async def drag(app: JarvisTui, pilot: Pilot, view, first: int, last: int) -> None:
    """Drags the mouse over rows `first` to `last` of `view`."""
    top = view.region.y - int(view.scroll_offset.y)
    await pilot.mouse_down(view, offset=(30, first))
    await pilot.hover(view, offset=(60, last))
    await pilot.mouse_up(view, offset=(60, last))
    await relayout(pilot)
    assert top == view.region.y - int(view.scroll_offset.y)


async def test_a_selection_over_a_wrapped_paragraph_copies_one_line_without_labels_or_times():
    board = FakeClipboard()
    async with running(FakeAgents([]), "transcript", (120, 40), board) as (_, app, pilot, _):
        view = app.transcript
        view.add_turn("Jarvis", PARAGRAPH, stamp="14:02")
        await relayout(pilot)
        rows = len(view.lines)
        assert rows > 2
        await drag(app, pilot, view, 0, rows - 1)
        assert app.bar._notice[0] == "copied" and app.bar._notice[1] > time.monotonic()
    assert board.texts == [PARAGRAPH]


async def test_a_selection_over_two_turns_keeps_the_break():
    board = FakeClipboard()
    async with running(FakeAgents([]), "transcript", (120, 40), board) as (_, app, pilot, _):
        view = app.transcript
        view.add_turn("You", "first words", stamp="14:02")
        view.add_turn("Jarvis", "second words\n\nthird words", stamp="14:03")
        await relayout(pilot)
        await drag(app, pilot, view, 0, len(view.lines) - 1)
    assert board.texts == ["first words\n\nsecond words\n\nthird words"]


async def test_a_selection_in_the_agent_view_copies_its_rows():
    agents = alpha_beta()
    agents.entry_list = [entry("text", text=PARAGRAPH)]
    board = FakeClipboard()
    async with running(agents, "tasks", (120, 40), board) as (_, app, pilot, _):
        await app._open_agent(agents.records[0].agent_id)
        await relayout(pilot)
        view = app.agent_view
        await drag(app, pilot, view, 0, len(view.lines) - 1)
    assert board.texts == [PARAGRAPH]


async def test_the_selection_state_holds_what_the_copier_reads():
    board = FakeClipboard()
    async with running(FakeAgents([]), "transcript", (120, 40), board) as (_, app, pilot, _):
        view = app.transcript
        view.add_turn("Jarvis", PARAGRAPH)
        await relayout(pilot)
        await drag(app, pilot, view, 0, 1)
        state = app.screen._select_state
        assert state is not None, "Screen._select_state is gone; update SelectionCopier"
        assert state.start.container is view
        assert hasattr(state.start.container_pointer_delta, "y")
        assert hasattr(state.start.container_initial_scroll_offset, "y")
        assert hasattr(state.screen_offset, "y") and state.end is not None


async def test_the_selected_rows_are_shaded_in_their_content_cells_until_the_selection_clears():
    board = FakeClipboard()
    async with running(FakeAgents([]), "transcript", (120, 40), board) as (_, app, pilot, _):
        view = app.transcript
        view.add_turn("Jarvis", PARAGRAPH, stamp="14:02")
        await relayout(pilot)
        app._copier.shade(app.screen)
        assert view._shaded is None
        await drag(app, pilot, view, 0, 1)
        app._copier.shade(app.screen)
        assert view._shaded == (0, 1)
        shaded = [s.style.bgcolor for s in view.render_line(0)._segments if s.style]
        assert any(c is not None and c.name == INK_FAINT for c in shaded)
        label = view.render_line(0)._segments[0]
        assert not (label.style and label.style.bgcolor and label.style.bgcolor.name == INK_FAINT)
        app.screen.clear_selection()
        app._copier.shade(app.screen)
        assert view._shaded is None


async def test_the_pane_stays_on_the_background_colour_while_a_selection_exists():
    board = FakeClipboard()
    async with running(FakeAgents([]), "transcript", (120, 40), board) as (_, app, pilot, _):
        view = app.transcript
        view.add_turn("Jarvis", "short", stamp="14:02")
        await relayout(pilot)
        await drag(app, pilot, view, 0, 0)
        assert app.focused is view
        row = view.render_line(5)
        assert {s.style.bgcolor.name for s in row if s.style and s.style.bgcolor} == {BG}
