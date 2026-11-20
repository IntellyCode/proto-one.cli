import time

from rich.table import Table
from rich.text import Text
from textual.events import Click
from textual.message import Message
from textual.widgets import Static

from jarvis.contracts import WorkerEvent
from jarvis.ui.elapsed import run_time
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.worker_summary import WorkerSummary

CORE_WIDTH = 10
META_WIDTH = 22
HOVER = "#181611"
SELECTED = "#211d15"
LOOKS = {
    "queued": ("○", INK_DIM, "waiting"),
    "running": ("●", STEEL, "running"),
    "waiting": ("◐", BRASS, "with you"),
    "done": ("✓", BRASS, "done"),
    "failed": ("✕", "#b88a8a", "failed"),
    "cancelled": ("–", INK_DIM, "cancelled"),
}
HINT = "⏎ open the worker · ← fold"


class WorkerRow(Static):
    """One worker task of the work page: its core, a sentence and its status.

    The row has a core column, a summary column and a status column that ends in a `▸` mark.
    Collapsed, the summary is one line. Expanded, it holds the whole sentence set, the task's
    facts and the key hint. The status column shows the task's run time: it counts up while the
    task runs, and `tick` redraws a running row once a second; an ended row shows its total.
    `show` takes the task's latest event and `WorkerSummary`. A click
    on the status column posts `Clicked` with `fold` set, a click elsewhere posts it with
    `fold` clear. The `-selected` class draws the brass bar and the raised background.
    """

    DEFAULT_CSS = f"""
    WorkerRow {{ height: auto; padding: 0 1 1 0; background: {BG}; }}
    WorkerRow:hover {{ background: {HOVER}; }}
    WorkerRow.-selected {{ background: {SELECTED}; }}
    """

    class Clicked(Message):
        """The owner clicked the row `task_id`; `fold` is set on the status column."""

        def __init__(self, task_id: str, fold: bool) -> None:
            super().__init__()
            self.task_id = task_id
            self.fold = fold

    def __init__(self, task_id: str) -> None:
        super().__init__()
        self.task_id = task_id
        self.expanded = False
        self._event: WorkerEvent | None = None
        self._summary: WorkerSummary | None = None

    def show(self, event: WorkerEvent, summary: WorkerSummary) -> None:
        """Draws the row from the task's latest `event` and its `summary` when either changed."""
        if (self._event == event and self._summary is not None
                and self._summary.text() == summary.text()):
            return
        self._event = event
        self._summary = summary
        self.redraw()

    def tick(self) -> None:
        """Draws the row again while its task runs, which advances the run time."""
        if self._event is not None and self._event.status == "running":
            self.redraw()

    def redraw(self) -> None:
        """Draws the row from the last event and summary with the current expansion."""
        event, summary = self._event, self._summary
        glyph, color, word = LOOKS[event.status]
        selected = self.has_class("-selected")
        grid = Table.grid(expand=True, padding=(0, 1, 0, 0))
        grid.add_column(width=1)
        named = bool(event.core)
        if named:
            grid.add_column(width=CORE_WIDTH, no_wrap=True, overflow="ellipsis")
        grid.add_column(ratio=1)
        grid.add_column(width=META_WIDTH, justify="right", no_wrap=True)
        sentence = Text(summary.text(), style=WARM if selected else INK)
        if self.expanded:
            body = Text(f"Asked: {summary.question()}\n", style=INK_DIM)
            body.append_text(sentence)
            body.append("\n" + summary.facts(), style=INK_DIM)
            body.append("\n" + HINT, style=INK_FAINT)
        else:
            body = sentence if named else Text(summary.question() or event.task_id, style=INK)
            body.no_wrap = True
            body.overflow = "ellipsis"
        meta = Text(f"{glyph} {word} ", style=color)
        worked = run_time(event, time.time())
        if worked is not None:
            meta.append(f"{worked} ", style=INK_DIM)
        meta.append("▾" if self.expanded else "▸", style=INK_DIM)
        cells = [Text("▌" if selected else " ", style=BRASS), body, meta]
        if named:
            cells.insert(1, Text(event.core, style=f"bold {WARM}"))
        grid.add_row(*cells)
        self.update(grid)

    def on_click(self, event: Click) -> None:
        """Posts `Clicked` for the row."""
        event.stop()
        fold = event.x >= self.size.width - META_WIDTH - 2
        self.post_message(self.Clicked(self.task_id, fold))
