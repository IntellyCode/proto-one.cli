from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.events import Key
from textual.message import Message
from textual.widgets import Static

from jarvis.contracts import WorkerEvent
from jarvis.ui.palette import BG, BRASS, INK_DIM, INK_FAINT
from jarvis.ui.worker_digest import WorkerDigest
from jarvis.ui.worker_row import WorkerRow
from jarvis.ui.worker_summary import WorkerSummary

EMPTY = "No workers yet. Ask Jarvis to look something up and a core picks it up here."
TICK_S = 1.0


class WorkerPicker(VerticalScroll):
    """A scrolling worker list of the work page, newest first.

    The live picker lists the tasks at work or waiting for the owner; the recent picker, built
    with `resumable`, lists the tasks that ended, and its `r` key posts `Resume`. A once-a-second
    tick redraws the run time of the running rows.

    Each row is a `WorkerRow`. The selection rests on the top row until the owner moves it; Up
    and Down move the brass selection, Right expands the selected row and Left folds it, and
    Enter, a click on a row or a double-click posts `Opened`. A click on a row's status column
    expands or folds that row.
    """

    DEFAULT_CSS = f"""
    WorkerPicker {{
        height: 1fr; background: {BG}; scrollbar-size-vertical: 1;
        scrollbar-background: {BG}; scrollbar-color: {INK_FAINT};
        scrollbar-color-hover: {INK_DIM}; scrollbar-color-active: {BRASS};
    }}
    WorkerPicker #workers-empty {{ color: {INK_DIM}; padding: 1 2; }}
    """
    BINDINGS = [
        Binding("up", "move(-1)", show=False),
        Binding("down", "move(1)", show=False),
        Binding("pageup", "move(-5)", show=False),
        Binding("pagedown", "move(5)", show=False),
        Binding("home", "move(-1000)", show=False),
        Binding("end", "move(1000)", show=False),
        Binding("enter", "open", show=False),
        Binding("right", "fold(1)", show=False),
        Binding("left", "fold(0)", show=False),
    ]

    class Opened(Message):
        """The owner opened the worker view of `task_id`."""

        def __init__(self, task_id: str) -> None:
            super().__init__()
            self.task_id = task_id

    class Resume(Message):
        """The owner asked to resume the ended task `task_id`."""

        def __init__(self, task_id: str) -> None:
            super().__init__()
            self.task_id = task_id

    def __init__(self, id: str | None = None, resumable: bool = False) -> None:
        super().__init__(id=id)
        self._resumable = resumable
        self._rows: dict[str, WorkerRow] = {}
        self._order: list[str] = []
        self._selected: str | None = None
        self._chosen = False

    def compose(self) -> ComposeResult:
        """Yields the line shown while no worker exists."""
        yield Static(EMPTY, id="workers-empty")

    def on_mount(self) -> None:
        """Starts the once-a-second tick of the running rows."""
        self.set_interval(TICK_S, self._tick)

    @property
    def selected(self) -> str | None:
        """The task id of the selected row."""
        return self._selected

    def show(self, workers: dict[str, WorkerEvent], digests: dict[str, WorkerDigest]) -> None:
        """Draws a row for every task of `workers` from its event and its `digests` sentence.

        A task seen for the first time takes the top row, and the row of a task gone from
        `workers` leaves the list; the selection stays on its task while the task stays.
        """
        for task_id in [task_id for task_id in self._order if task_id not in workers]:
            self._rows.pop(task_id).remove()
            self._order.remove(task_id)
            if self._selected == task_id:
                self._selected = None
                self._chosen = False
        ascending = sorted(workers.items(), key=lambda item: item[1].ts)
        fresh = [task_id for task_id, _ in reversed(ascending) if task_id not in self._rows]
        if fresh:
            top = self._rows[self._order[0]] if self._order else None
            self._rows.update({task_id: WorkerRow(task_id) for task_id in fresh})
            self.mount(*[self._rows[task_id] for task_id in fresh], before=top)
            self._order = fresh + self._order
        for task_id, event in ascending:
            digest = digests.get(task_id)
            self._rows[task_id].show(event, WorkerSummary(event, digest.text() if digest else ""))
        self.query_one("#workers-empty").display = not self._rows
        if not self._chosen and self._order and self._selected != self._order[0]:
            self._select(self._order[0])

    def _tick(self) -> None:
        for row in self._rows.values():
            row.tick()

    def on_key(self, event: Key) -> None:
        """Posts `Resume` for the selected row when `r` is pressed in a resumable picker."""
        if event.key == "r" and self._resumable and self._selected is not None:
            event.stop()
            self.post_message(self.Resume(self._selected))

    def action_move(self, delta: int) -> None:
        """Moves the selection by `delta` rows."""
        if self._order:
            index = self._order.index(self._selected)
            self._chosen = True
            self._select(self._order[min(max(index + delta, 0), len(self._order) - 1)])

    def action_open(self) -> None:
        """Posts `Opened` for the selected row."""
        if self._selected is not None:
            self.post_message(self.Opened(self._selected))

    def action_fold(self, expand: int) -> None:
        """Expands the selected row when `expand` is 1 and folds it when 0."""
        if self._selected is not None:
            row = self._rows[self._selected]
            row.expanded = bool(expand)
            row.redraw()

    def on_worker_row_clicked(self, event: WorkerRow.Clicked) -> None:
        """Selects the clicked row, then expands or folds it or opens its worker view."""
        event.stop()
        self.focus()
        self._chosen = True
        self._select(event.task_id)
        if event.fold:
            row = self._rows[event.task_id]
            row.expanded = not row.expanded
            row.redraw()
        else:
            self.post_message(self.Opened(event.task_id))

    def _select(self, task_id: str) -> None:
        if self._selected is not None:
            old = self._rows[self._selected]
            old.remove_class("-selected")
            old.redraw()
        self._selected = task_id
        row = self._rows[task_id]
        row.add_class("-selected")
        row.redraw()
        row.scroll_visible()
