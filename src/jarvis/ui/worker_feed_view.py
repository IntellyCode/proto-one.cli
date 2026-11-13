from collections import deque

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, RichLog, Static

from jarvis.contracts import WorkerEvent, WorkerStream
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, WARM

LABEL_WIDTH = 10
LABELS = {"prompt": "to worker", "text": "worker", "call": "tool", "result": "result",
          "question": "asks"}


class WorkerFeedView(Vertical):
    """The live worker view: one worker task's stream as it happens.

    A Back button and a header line with the task's core, model, effort and status sit
    above a log of the stream. `open` shows a task's kept entries; `add` appends each later
    entry of that task once, in `seq` order; `note` appends a line from Jarvis about the
    owner's message. Each entry is a label column and its text: the queries the worker took
    up, its text, its tool calls, its tool results in compact form and its questions. The log
    keeps its latest `max_lines` lines.
    """

    DEFAULT_CSS = f"""
    WorkerFeedView {{ padding: 0 4; background: {BG}; height: 1fr; }}
    #worker-top {{ height: 1; }}
    #worker-back {{ width: auto; min-width: 8; height: 1; background: {BG}; color: {WARM};
        text-style: bold; }}
    #worker-head {{ width: 1fr; height: 1; color: {INK_DIM}; padding: 0 2; }}
    #worker-log {{ height: 1fr; background: {BG}; }}
    """

    def __init__(self, max_lines: int, id: str | None = None) -> None:
        super().__init__(id=id)
        self._max_lines = max_lines
        self.task_id: str | None = None
        self._seq = 0
        self._rows: deque[Text] = deque(maxlen=max_lines)
        self._filled = False

    def compose(self) -> ComposeResult:
        """Yields the Back button and the header, then the log."""
        with Horizontal(id="worker-top"):
            yield Button("← Back", id="worker-back", compact=True)
            yield Static("", id="worker-head")
        yield RichLog(
            id="worker-log", wrap=True, markup=False, min_width=20, max_lines=self._max_lines
        )

    def open(self, task_id: str, entries: list[WorkerStream]) -> None:
        """Shows the task's kept `entries` and follows the task from here on.

        The log fills once the view is on screen, at the full width of its content region.
        """
        self.task_id = task_id
        self._rows.clear()
        self._rows.extend(_line(entry) for entry in entries)
        self._seq = entries[-1].seq if entries else 0
        self._filled = False
        self.call_after_refresh(self._fill)

    def add(self, entry: WorkerStream) -> None:
        """Appends `entry` when it belongs to the open task and comes after the shown ones."""
        if entry.task_id != self.task_id or entry.seq <= self._seq:
            return
        self._seq = entry.seq
        self._append(_line(entry))

    def note(self, text: str) -> None:
        """Appends a line from Jarvis about the owner's message."""
        self._append(_row("jarvis", text, INK_FAINT))

    def on_resize(self) -> None:
        """Draws the log again at the new width."""
        if self.task_id is not None:
            self.call_after_refresh(self._fill)

    def _append(self, row: Text) -> None:
        self._rows.append(row)
        if self._filled:
            self._write(row)

    def _fill(self) -> None:
        log = self.query_one(RichLog)
        log.clear()
        for row in self._rows:
            self._write(row)
        self._filled = True

    def _write(self, row: Text) -> None:
        log = self.query_one(RichLog)
        log.write(row, width=log.scrollable_content_region.width)

    def head(self, event: WorkerEvent | None) -> None:
        """Shows the task's core, model, effort and status from its latest event."""
        text = "" if event is None else (
            f"{event.core or event.task_id} · {event.model or '—'} {event.effort} · "
            f"{event.status}")
        self.query_one("#worker-head", Static).update(text)


def _line(entry: WorkerStream) -> Text:
    ink = WARM if entry.is_error else INK_DIM if entry.kind == "result" else INK
    return _row(LABELS[entry.kind], entry.text, ink)


def _row(label: str, text: str, ink: str) -> Text:
    row = Text(f"{label:<{LABEL_WIDTH}}", style=BRASS)
    row.append(text, style=ink)
    return row
