from datetime import datetime
from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Static

from jarvis.contracts import AgentRecord
from jarvis.ui.agent_summary import AgentSummaries
from jarvis.ui.palette import BG, BRASS, INK_DIM, INK_FAINT, WARM
from jarvis.ui.task_card import TaskCard
from jarvis.ui.task_row import TaskRow

TWO_COLUMNS_FROM = 120
MEASURE = 100
GUTTER = 2
EMPTY = "No agents yet. Ask Jarvis to hand something to a core and it appears here."
RECENT_HEAD = Text.assemble(("Recent", f"bold {WARM}"))


def columns_for(width: int) -> int:
    """Returns the number of row columns for a pane `width` cells wide: two from 100 cells."""
    return 2 if width >= TWO_COLUMNS_FROM else 1


def group_of(ts: float, now: float) -> str:
    """Returns the heading of the history group that holds the time `ts` seen at `now`."""
    days = (datetime.fromtimestamp(now).date() - datetime.fromtimestamp(ts).date()).days
    if days <= 0:
        return "Earlier today"
    if days == 1:
        return "Yesterday"
    return "This week" if days < 7 else "Older"


class TaskGrid(Widget):
    """The widgets of one section, laid out in `columns` columns and read row by row."""

    DEFAULT_CSS = """
    TaskGrid {
        height: auto; layout: grid; grid-size: 1; grid-rows: auto; grid-gutter: 0 2; width: 1fr;
    }
    """


class LiveStack(Vertical):
    """One column of live cards; each card keeps its own height."""

    DEFAULT_CSS = "LiveStack { height: auto; width: 1fr; }"


class LiveStacks(Horizontal):
    """The live section: two independent `LiveStack` columns side by side.

    A card that grows pushes down only the cards of its own column.
    """

    DEFAULT_CSS = "LiveStacks { height: auto; width: 1fr; }"

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.stacks = (LiveStack(id="stack-0"), LiveStack(id="stack-1"))

    def compose(self) -> ComposeResult:
        """Yields the two columns."""
        yield from self.stacks


class TaskPicker(VerticalScroll, can_focus=True):
    """The agents of the Tasks page: a `TaskCard` per live agent, `TaskRow`s for the recent ones.

    `show` takes the records, the `AgentSummaries` and the wall-clock time. An agent with a core
    has a card in the live section, in core order. From `TWO_COLUMNS_FROM` cells the cards of
    odd cores stack in the left column and those of even cores in the right column, each column
    laid out on its own; below that width one column holds them all. A recent agent, one
    without a core, has a row under the `RECENT_HEAD` heading, newest finished first.
    One selection moves over both sections: Up and Down move within a column of cards or a
    line of rows, and from the end of a column of cards into the first row. On a card Left and
    Right move to the card at the same height in the neighbouring column. Enter or a
    double-click on a card or a row posts `Operated` with `open`, Delete or Backspace `delete`;
    every selection change posts `Selected`.
    """

    DEFAULT_CSS = f"""
    TaskPicker {{
        height: 1fr; background: {BG}; scrollbar-size-vertical: 1;
        scrollbar-background: {BG}; scrollbar-color: {INK_FAINT};
        scrollbar-color-hover: {INK_DIM}; scrollbar-color-active: {BRASS};
    }}
    TaskPicker {{ align-horizontal: center; }}
    TaskPicker #tasks-empty, TaskPicker #recent-head {{ width: 1fr; }}
    TaskPicker #tasks-empty {{ color: {INK_DIM}; padding: 1 2; }}
    TaskPicker #recent-head {{ height: 1; margin-top: 1; padding: 0 1; }}
    TaskPicker .group-head {{ height: auto; padding: 1 1 0 1; color: {INK_DIM}; }}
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
        self.live = LiveStacks(id="live-rows")
        self.recent = TaskGrid(id="recent-rows")
        self.empty = Static(EMPTY, id="tasks-empty")
        self.recent_head = Static(RECENT_HEAD, id="recent-head")
        self._rows: dict[str, TaskCard | TaskRow] = {}
        self._heads: dict[str, Static] = {}
        self._sections: dict[str, bool] = {}
        self._placed: dict[str, int] = {}
        self._live_ids: list[str] = []
        self._columns: list[list[str]] = [[]]
        self._recent_ids: list[str] = []
        self._selected: str | None = None
        self._shown: tuple[list[AgentRecord], AgentSummaries, float] | None = None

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
        """Sets the column count of the live section and places the rows in its columns."""
        columns = self.columns
        measure = columns * MEASURE + GUTTER * (columns - 1)
        for widget in (self.live, self.recent, self.empty, self.recent_head):
            widget.styles.max_width = measure
        self.live.stacks[0].styles.margin = (0, GUTTER if columns == 2 else 0, 0, 0)
        self.live.stacks[1].display = columns == 2
        self.recent.styles.grid_size_columns = columns
        if self._shown is not None:
            self.show(*self._shown)

    def show(self, records: list[AgentRecord], summaries: AgentSummaries, now: float) -> None:
        """Draws a row for every record of `records` for the wall-clock time `now`.

        The row of an agent that leaves the list is removed, and the row of an agent that
        becomes recent moves to the recent section.
        """
        self._shown = (records, summaries, now)
        live = sorted((r for r in records if r.core is not None), key=lambda r: r.core)
        recent = sorted(
            (r for r in records if r.core is None),
            key=lambda r: r.ended_ts or r.started_ts,
            reverse=True,
        )
        present = {r.agent_id: r.core is None for r in records}
        stack_of = {r.agent_id: self._stack_index(r) for r in live}
        for agent_id in [
            a
            for a in self._rows
            if self._sections.get(a) != present.get(a)
            or (present.get(a) is False and self._placed.get(a) != stack_of.get(a))
        ]:
            self._rows.pop(agent_id).remove()
            self._sections.pop(agent_id)
            self._placed.pop(agent_id, None)
        for record in live:
            if record.agent_id not in self._rows:
                self._rows[record.agent_id] = TaskCard(record.agent_id)
                self._sections[record.agent_id] = False
                self._placed[record.agent_id] = stack_of[record.agent_id]
                self.live.stacks[stack_of[record.agent_id]].mount(self._rows[record.agent_id])
        for record in recent:
            if record.agent_id not in self._rows:
                self._rows[record.agent_id] = TaskRow(record.agent_id)
                self._sections[record.agent_id] = True
                self.recent.mount(self._rows[record.agent_id])
        self._live_ids = [r.agent_id for r in live]
        self._recent_ids = [r.agent_id for r in recent]
        self._columns = [
            [r.agent_id for r in live if stack_of[r.agent_id] == k] for k in range(self.columns)
        ]
        wanted = [
            (self.live.stacks[k], [self._rows[i] for i in self._columns[k]])
            for k in range(self.columns)
        ]
        wanted.append((self.recent, self._history(recent, now)))
        for grid, widgets in wanted:
            for index, widget in enumerate(widgets):
                if widget.parent is None:
                    grid.mount(widget)
                children = grid.children
                if widget in children and (index >= len(children) or children[index] is not widget):
                    grid.move_child(widget, before=index)
        keep = {id(w) for _, ws in wanted for w in ws}
        for label in [k for k, head in self._heads.items() if id(head) not in keep]:
            self._heads.pop(label).remove()
        for record in records:
            self._rows[record.agent_id].show(record, summaries, now)
        self.empty.display = not records
        self.recent_head.display = bool(recent)
        if self._selected not in self._rows:
            self._selected = self.row_ids[0] if self.row_ids else None
            if self._selected:
                self._rows[self._selected].add_class("-selected")

    def _stack_index(self, record: AgentRecord) -> int:
        """Returns the column of the card of `record`: odd cores left, even cores right."""
        return (record.core - 1) % 2 if self.columns == 2 else 0

    def _history(self, recent: list[AgentRecord], now: float) -> list[Widget]:
        """Returns the group headings and the items of the history list in display order.

        A heading starts a grid row and spacers fill the cells around it.
        """
        out: list[Widget] = []
        last, cells = None, 0
        columns = self.columns
        for record in recent:
            label = group_of(record.ended_ts or record.started_ts, now)
            if label != last:
                while cells % columns:
                    out.append(self._head(f"pad{len(out)}", ""))
                    cells += 1
                out.append(self._head(label, label))
                cells += 1
                while cells % columns:
                    out.append(self._head(f"pad{len(out)}", ""))
                    cells += 1
                last = label
            out.append(self._rows[record.agent_id])
            cells += 1
        return out

    def _head(self, key: str, text: str) -> Static:
        if key not in self._heads:
            self._heads[key] = Static(text, classes="group-head")
        return self._heads[key]

    def toggle_expand(self) -> None:
        """Doubles the selected card or opens the selected history item, or folds it again."""
        if self._selected is not None:
            row = self._rows[self._selected]
            row.expanded = not row.expanded
            if isinstance(row, TaskCard):
                row.scroll = 0
            row.set_class(row.expanded, "-expanded")
            row.redraw(force=True)

    def action_move(self, direction: int) -> None:
        """Moves the selection one row down (`direction` 1) or up (-1), across the sections."""
        if self._selected is None:
            return
        row = self._rows[self._selected]
        if isinstance(row, TaskCard):
            if row.can_scroll(direction):
                row.scroll_by(direction)
                return
            column = next(c for c in self._columns if self._selected in c)
            target = column.index(self._selected) + direction
            if 0 <= target < len(column):
                self._select(column[target])
            elif direction > 0 and self._recent_ids:
                self._select(self._recent_ids[0])
            return
        step = self.columns
        index = self._recent_ids.index(self._selected)
        local = index + direction * step
        if 0 <= local < len(self._recent_ids):
            self._select(self._recent_ids[local])
        elif direction > 0 and index // step < (len(self._recent_ids) - 1) // step:
            self._select(self._recent_ids[-1])
        elif direction < 0 and self._live_ids:
            self._select(self._live_ids[-1])

    def action_fold(self, expand: int) -> None:
        """Moves the selection to the card at the same height in the neighbouring column.

        `expand` 1 moves to the right column, 0 to the left one.
        """
        if self._selected is None or not isinstance(self._rows[self._selected], TaskCard):
            return
        side = next(k for k, c in enumerate(self._columns) if self._selected in c)
        index = self._columns[side].index(self._selected)
        other = side + (1 if expand else -1)
        if 0 <= other < len(self._columns) and self._columns[other]:
            self._select(self._columns[other][min(index, len(self._columns[other]) - 1)])

    def action_operate(self, operation: str) -> None:
        """Posts `Operated` for the selected agent."""
        if self._selected is not None:
            self.post_message(self.Operated(operation, self._selected))

    def on_task_card_clicked(self, event: TaskCard.Clicked) -> None:
        """Selects the clicked card; a double-click posts `Operated` with `open`."""
        event.stop()
        self.focus()
        self._select(event.agent_id)
        if event.chain >= 2:
            self.post_message(self.Operated("open", event.agent_id))

    def on_task_row_clicked(self, event: TaskRow.Clicked) -> None:
        """Selects the clicked item; a double-click posts `Operated` with `open`."""
        event.stop()
        self.focus()
        self._select(event.agent_id)
        if event.chain >= 2:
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
