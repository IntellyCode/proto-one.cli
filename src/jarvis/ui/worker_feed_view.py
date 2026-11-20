import time
from collections import deque

from rich.console import RenderableType
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.events import Click
from textual.widgets import Button, Static

from jarvis.contracts import WorkerEvent, WorkerStream
from jarvis.ui.elapsed import clock, run_time
from jarvis.ui.feed_row import JARVIS, FeedRow
from jarvis.ui.following_log import FollowingLog
from jarvis.ui.palette import BG, BRASS, INK_DIM, WARM

WORKER_PAGE = "worker"


class WorkerFeedView(Vertical):
    """The live worker view: one worker task's stream as it happens.

    A Back button and a header line with the task's core, model, effort and status sit above an
    agent line and a log of the stream. `open` shows a task's kept entries; `add` appends each
    later entry of that task once, in `seq` order; `note` appends a line from Jarvis about the
    owner's message. The log reads as a conversation of two columns, name and text: the queries
    sent to the worker and its replies as Jarvis, the owner's messages as You, and each tool
    call as a grey line with the tool's short name. Consecutive tool calls share one line that
    shows the latest tool; the next text or agent line starts a new entry, and the next tool
    after it opens a new tool line. The log keeps its latest `max_lines` lines, follows its tail
    while the owner is at the bottom and holds its place while he reads above.

    A sub-agent the worker launches shows as a grey `Agent · description` line in the worker's
    log and as an entry on the agent line, which appears with the first sub-agent. Each agent
    keeps its own log: the worker's, and one per sub-agent holding its calls and text.
    `move` shifts the cursor along the agent line, `enter` opens the agent under the cursor, a
    click on an entry of the agent line opens that agent's log, and `back` returns from a
    sub-agent's log to the worker's. `agent` is the id of the open sub-agent, `None`
    while the worker's log is open, and `label` is its description.
    """

    DEFAULT_CSS = f"""
    WorkerFeedView {{ padding: 0 4; background: {BG}; height: 1fr; }}
    #worker-top {{ height: 1; }}
    #worker-back {{ width: auto; min-width: 8; height: 1; background: {BG}; color: {WARM};
        text-style: bold; }}
    #worker-head {{ width: 1fr; height: 1; color: {INK_DIM}; padding: 0 2; }}
    #worker-agents {{ height: 1; color: {INK_DIM}; display: none; }}
    #worker-log {{ width: 1fr; height: 1fr; background: {BG}; }}
    """

    def __init__(self, max_lines: int, id: str | None = None) -> None:
        super().__init__(id=id)
        self._max_lines = max_lines
        self.task_id: str | None = None
        self._seq = 0
        self._rows: dict[str | None, deque[RenderableType]] = {}
        self._tool_tail: dict[str | None, bool] = {}
        self._labels: dict[str, str] = {}
        self._launched: dict[str, float] = {}
        self._ended: float | None = None
        self._shown: str | None = None
        self._cursor = 0
        self._filled = False
        self._spans: list[range] = []

    @property
    def agent(self) -> str | None:
        """The id of the open sub-agent, or `None` while the worker's own log is open."""
        return self._shown

    @property
    def label(self) -> str | None:
        """The description of the open sub-agent, or `None` while the worker's log is open."""
        return None if self._shown is None else self._labels[self._shown]

    def compose(self) -> ComposeResult:
        """Yields the Back button and the header, the agent line, then the log."""
        with Horizontal(id="worker-top"):
            yield Button("← Back", id="worker-back", compact=True)
            yield Static("", id="worker-head")
        yield Static("", id="worker-agents")
        yield FollowingLog(
            id="worker-log", wrap=True, markup=False, min_width=20, max_lines=self._max_lines
        )

    def open(self, task_id: str, entries: list[WorkerStream]) -> None:
        """Shows the task's kept `entries` and follows the task from here on.

        The log fills once the view is on screen, at the full width of its content region.
        """
        self.task_id = task_id
        self._rows = {None: deque(maxlen=self._max_lines)}
        self._tool_tail = {}
        self._labels = {}
        self._launched = {}
        self._ended = None
        self._shown = None
        self.query_one(FollowingLog).following = True
        self._cursor = 0
        self._filled = False
        for entry in entries:
            self._place(entry)
        self._seq = entries[-1].seq if entries else 0
        self._draw_agents()
        self.call_after_refresh(self._fill)

    def add(self, entry: WorkerStream) -> None:
        """Appends `entry` when it belongs to the open task and comes after the shown ones."""
        if entry.task_id != self.task_id or entry.seq <= self._seq:
            return
        self._seq = entry.seq
        self._place(entry)
        if entry.kind == "agent":
            self._draw_agents()

    def note(self, text: str, name: str = JARVIS) -> None:
        """Appends a row of `name` to the open log: the owner's message as `You`, Jarvis's reply."""
        self._append(FeedRow(name, text).render(), self._shown)

    def move(self, delta: int) -> None:
        """Moves the cursor of the agent line by `delta` entries."""
        self._cursor = min(max(self._cursor + delta, 0), len(self._labels))
        self._draw_agents()

    def enter(self) -> bool:
        """Opens the agent under the cursor; returns whether that changed the open log."""
        pages = [None, *self._labels]
        if pages[self._cursor] == self._shown:
            return False
        self._open_page(pages[self._cursor])
        return True

    def back(self) -> bool:
        """Returns from a sub-agent's log to the worker's; returns whether one was open."""
        if self._shown is None:
            return False
        self._cursor = 0
        self._open_page(None)
        return True

    def on_resize(self) -> None:
        """Draws the log again at the new width."""
        if self.task_id is not None:
            self.call_after_refresh(self._fill)

    def on_click(self, event: Click) -> None:
        """Opens the log of the agent-line entry under a click."""
        if event.widget is not self.query_one("#worker-agents"):
            return
        for index, span in enumerate(self._spans):
            if event.x in span:
                self._cursor = index
                self.enter()
                self._draw_agents()
                event.stop()
                return

    def _place(self, entry: WorkerStream) -> None:
        if entry.kind == "agent":
            self._labels[entry.agent] = entry.text
            self._launched[entry.agent] = entry.ts
            self._rows[entry.agent] = deque(maxlen=self._max_lines)
            self._tool_tail.pop(entry.agent, None)
        row = _line(entry)
        if row is None:
            return
        page = None if entry.kind == "agent" else entry.agent
        if entry.kind == "call" and self._tool_tail.get(page):
            self._rows[page][-1] = row
            if self._filled and page == self._shown:
                self._fill()
            return
        self._append(row, page, tool=entry.kind == "call")

    def _append(self, row: RenderableType, page: str | None, tool: bool = False) -> None:
        self._tool_tail[page] = tool
        self._rows.setdefault(page, deque(maxlen=self._max_lines)).append(row)
        if self._filled and page == self._shown:
            self._write(row)

    def _open_page(self, page: str | None) -> None:
        self._shown = page
        self.query_one(FollowingLog).following = True
        self._filled = False
        self._draw_agents()
        self.call_after_refresh(self._fill)

    def _fill(self) -> None:
        def draw() -> None:
            for row in self._rows.get(self._shown, ()):
                self._write(row)

        self.query_one(FollowingLog).redraw(draw)
        self._filled = True

    def _write(self, row: RenderableType) -> None:
        log = self.query_one(FollowingLog)
        log.write(row, width=log.scrollable_content_region.width)

    def _draw_agents(self) -> None:
        line = self.query_one("#worker-agents", Static)
        line.display = bool(self._labels)
        text = Text("agents  ")
        end = time.time() if self._ended is None else self._ended
        pages = [None, *self._labels]
        self._spans = []
        for index, page in enumerate(pages):
            name = WORKER_PAGE if page is None else self._labels[page]
            open_ = page == self._shown
            style = f"{'bold ' if open_ else ''}{BRASS if index == self._cursor else INK_DIM}"
            start = text.cell_len
            worked = "" if page is None else f" {clock(end - self._launched[page])}"
            text.append(f"{'▸ ' if open_ else '  '}{name}{worked}", style=style)
            self._spans.append(range(start, text.cell_len))
            text.append("   ")
        line.update(text)

    def head(self, event: WorkerEvent | None) -> None:
        """Shows the task's core, model, effort, status and run time from its latest event.

        An open sub-agent's description follows. The agent line's times advance with the call.
        """
        self._ended = None
        if event is not None and event.status != "running":
            self._ended = event.finished_ts or event.ts
        self._draw_agents()
        text = "" if event is None else (
            f"{event.core or event.task_id} · {event.model or '—'} {event.effort} · "
            f"{event.status}")
        worked = None if event is None else run_time(event, time.time())
        if worked is not None:
            text += f" · {worked}"
        if self.label is not None:
            text += f" · sub-agent {self.label}"
        self.query_one("#worker-head", Static).update(text)


def _line(entry: WorkerStream) -> RenderableType | None:
    row = FeedRow.of(entry)
    return None if row is None else row.render()
