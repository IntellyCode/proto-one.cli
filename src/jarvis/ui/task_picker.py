from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Static

from jarvis.contracts import AgentRecord
from jarvis.ui.agent_summary import AgentSummaries
from jarvis.ui.palette import BG, BRASS, INK_DIM, INK_FAINT, WARM
from jarvis.ui.task_card import TaskCard
from jarvis.ui.task_row import TaskRow

TWO_COLUMNS_FROM = 100
EMPTY = "No agents yet. Ask Jarvis to hand something to a core and it appears here."
RECENT_HEAD = Text.assemble(
    ("Recent", f"bold {WARM}"),
    ("   click selects · double-click or enter opens · del deletes", INK_DIM),
)


def columns_for(width: int) -> int:
    """Returns the number of row columns for a pane `width` cells wide: two from 100 cells."""
    return 2 if width >= TWO_COLUMNS_FROM else 1


class TaskGrid(Widget):
    """The widgets of one section, laid out in `columns` columns and read row by row."""

    DEFAULT_CSS = """
    TaskGrid { height: auto; layout: grid; grid-size: 1; grid-rows: auto; grid-gutter: 0 2; }
    """


class TaskPicker(VerticalScroll, can_focus=True):
    """The agents of the Tasks page: a `TaskCard` per live agent, `TaskRow`s for the recent ones.

    `show` takes the records, the `AgentSummaries` and the wall-clock time. An agent with a core
    has a card in the live section, newest first, in two columns from `TWO_COLUMNS_FROM` cells
    and one column below; a recent agent, one without a core, has a row under the `RECENT_HEAD`
    heading, newest finished first. One selection moves over both sections: Up and Down move a
    line of cards or a row. On a card Left and Right move to the neighbour in its line; on a row
    Right expands it and Left folds it. A click on a card or a row selects it; Enter or a
    double-click posts `Operated` with `open`, a click on a row's status column expands or folds
    that row, Delete or Backspace posts `delete`; every selection change posts `Selected`.
    """

    DEFAULT_CSS = f"""
    TaskPicker {{
        height: 1fr; background: {BG}; scrollbar-size-vertical: 1;
        scrollbar-background: {BG}; scrollbar-color: {INK_FAINT};
        scrollbar-color-hover: {INK_DIM}; scrollbar-color-active: {BRASS};
    }}
    TaskPicker #tasks-empty {{ color: {INK_DIM}; padding: 1 2; }}
    TaskPicker #recent-head {{ height: 1; margin-top: 1; }}
    """
    BINDINGS = [
        Binding("up", "move(-1)", show=False),
        Binding("down", "move(1)", show=False),
        Binding("enter", "operate('open')", show=False),
        Binding("right", "fold(1)", show=False),
        Binding("left", "fold(0)", show=False),
        Binding("delete,backspace", "operate('delete')", show=False),
    ]
    KEYS = ("up", "down", "left", "right", "enter", "delete", "backspace")

    class Selected(Message):
        """The selection moved to another agent."""

    class Operated(Message):
        """The owner asked for `operation` on the agent `agent_id`."""

        def __init__(self, operation: str, agent_id: str) -> None:
            super().__init__()
            self.operation = operation
            self.agent_id = agent_id

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.live = TaskGrid(id="live-rows")
        self.recent = TaskGrid(id="recent-rows")
        self.recent.styles.grid_size_columns = 1
        self.empty = Static(EMPTY, id="tasks-empty")
        self.recent_head = Static(RECENT_HEAD, id="recent-head")
        self._rows: dict[str, TaskCard | TaskRow] = {}
        self._sections: dict[str, bool] = {}
        self._live_ids: list[str] = []
        self._recent_ids: list[str] = []
        self._selected: str | None = None

    def compose(self) -> ComposeResult:
        """Yields the empty line, the live rows, the Recent heading and the recent rows."""
        yield self.empty
        yield self.live
        yield self.recent_head
        yield self.recent

    @property
    def columns(self) -> int:
        """The number of row columns at the widget's width."""
        return columns_for(self.size.width)

    @property
    def selected_id(self) -> str | None:
        """The id of the selected agent, None while there are no agents."""
        return self._selected

    @property
    def row_ids(self) -> list[str]:
        """The ids of the rows in reading order: the live ones, then the recent ones."""
        return self._live_ids + self._recent_ids

    def on_resize(self) -> None:
        """Sets the column count of the live section."""
        self.live.styles.grid_size_columns = self.columns

    def show(self, records: list[AgentRecord], summaries: AgentSummaries, now: float) -> None:
        """Draws a row for every record of `records` for the wall-clock time `now`.

        The row of an agent that leaves the list is removed, and the row of an agent that
        becomes recent moves to the recent section.
        """
        live = sorted((r for r in records if r.core is not None), key=lambda r: -r.started_ts)
        recent = sorted(
            (r for r in records if r.core is None),
            key=lambda r: r.ended_ts or r.started_ts,
            reverse=True,
        )
        present = {r.agent_id: r.core is None for r in records}
        for agent_id in [a for a in self._rows if self._sections.get(a) != present.get(a)]:
            self._rows.pop(agent_id).remove()
            self._sections.pop(agent_id)
        for grid, group in ((self.live, live), (self.recent, recent)):
            for record in group:
                if record.agent_id not in self._rows:
                    self._rows[record.agent_id] = (TaskRow if record.core is None else TaskCard)(
                        record.agent_id
                    )
                    self._sections[record.agent_id] = record.core is None
                    grid.mount(self._rows[record.agent_id])
        self._live_ids = [r.agent_id for r in live]
        self._recent_ids = [r.agent_id for r in recent]
        for grid, ids in ((self.live, self._live_ids), (self.recent, self._recent_ids)):
            mounted = [self._rows[a] for a in ids if self._rows[a] in grid.children]
            for index, row in enumerate(mounted):
                if grid.children[index] is not row:
                    grid.move_child(row, before=index)
        for record in records:
            self._rows[record.agent_id].show(record, summaries, now)
        self.empty.display = not records
        self.recent_head.display = bool(recent)
        if self._selected not in self._rows:
            self._selected = self.row_ids[0] if self.row_ids else None
            if self._selected:
                self._rows[self._selected].add_class("-selected")

    def action_move(self, direction: int) -> None:
        """Moves the selection one row down (`direction` 1) or up (-1), across the sections."""
        ids = self.row_ids
        if self._selected is None:
            return
        index = ids.index(self._selected)
        count = len(self._live_ids)
        start, size = (0, count) if index < count else (count, len(ids) - count)
        step = self.columns
        local = index - start + direction * step
        if 0 <= local < size:
            target = start + local
        elif direction > 0 and (index - start) // step < (size - 1) // step:
            target = start + size - 1
        elif direction > 0 and start == 0 and self._recent_ids:
            target = count
        elif direction < 0 and start > 0 and count:
            target = count - 1
        else:
            return
        self._select(ids[target])

    def action_fold(self, expand: int) -> None:
        """Expands the selected row when `expand` is 1 and folds it when 0.

        On a card the action moves the selection to the card to the right (1) or left (0).
        """
        if self._selected is None:
            return
        row = self._rows[self._selected]
        if isinstance(row, TaskCard):
            index = self._live_ids.index(self._selected)
            target = index + (1 if expand else -1)
            same_line = target // self.columns == index // self.columns
            if 0 <= target < len(self._live_ids) and same_line:
                self._select(self._live_ids[target])
            return
        row.expanded = bool(expand)
        row.redraw()

    def action_operate(self, operation: str) -> None:
        """Posts `Operated` for the selected agent."""
        if self._selected is not None:
            self.post_message(self.Operated(operation, self._selected))

    def on_task_card_clicked(self, event: TaskCard.Clicked) -> None:
        """Selects the clicked card; a double-click posts `Operated` with `open`."""
        event.stop()
        self.focus()
        self._select(event.agent_id)
        if event.double:
            self.post_message(self.Operated("open", event.agent_id))

    def on_task_row_clicked(self, event: TaskRow.Clicked) -> None:
        """Selects the clicked row; its status column folds it, a double-click elsewhere opens."""
        event.stop()
        self.focus()
        self._select(event.agent_id)
        if event.fold:
            if not event.double:
                row = self._rows[event.agent_id]
                row.expanded = not row.expanded
                row.redraw()
        elif event.double:
            self.post_message(self.Operated("open", event.agent_id))

    def _select(self, agent_id: str) -> None:
        if agent_id == self._selected:
            return
        if self._selected in self._rows:
            old = self._rows[self._selected]
            old.remove_class("-selected")
            old.redraw()
        self._selected = agent_id
        row = self._rows[agent_id]
        row.add_class("-selected")
        row.redraw()
        row.scroll_visible()
        self.post_message(self.Selected())
