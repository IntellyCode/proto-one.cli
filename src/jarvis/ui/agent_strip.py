import time
from typing import Any

from rich.cells import cell_len
from rich.text import Text
from textual.binding import Binding
from textual.events import Blur, Click, Key
from textual.message import Message
from textual.widget import Widget

from jarvis.contracts import AgentRecord, AgentStatus
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, STEEL, WARM
from jarvis.ui.status_bar import MARGIN

MAX_ROWS = 5
FAILED = "#b85c4a"
DOTS: dict[AgentStatus, str] = {
    "starting": BRASS,
    "running": BRASS,
    "idle": STEEL,
    "stopped": INK_DIM,
    "failed": FAILED,
}
NAME_WIDTH = 16
TIME_WIDTH = 8


class AgentStrip(Widget, can_focus=True):
    """The agent strip: one row per agent at the bottom of the transcript view.

    `show` takes the agents' records; the strip takes no rows while the list is empty and
    otherwise one row per agent up to `MAX_ROWS`, then scrolls to keep the selected row in view.
    A row holds a status dot (brass starting or running, steel idle, dim stopped, red failed),
    the agent's name, its task cut to the width and its running time. Up and Down or a click
    select a row; Enter or a click posts `Opened` for it. Delete posts `Deleted` for the
    selected row after a second Delete press, the first one asking for the confirmation on the
    row; any other key, a selection or leaving the strip cancels it.
    """

    DEFAULT_CSS = f"""
    AgentStrip {{ height: 0; display: none; padding: 0 {MARGIN}; background: {BG}; }}
    """
    BINDINGS = [
        Binding("up", "select(-1)", show=False),
        Binding("down", "select(1)", show=False),
        Binding("enter", "open", show=False),
        Binding("delete", "delete", show=False),
    ]

    class Opened(Message):
        """The owner opened the agent `agent_id`."""

        def __init__(self, agent_id: str) -> None:
            super().__init__()
            self.agent_id = agent_id

    class Deleted(Message):
        """The owner confirmed the deletion of the agent `agent_id`."""

        def __init__(self, agent_id: str) -> None:
            super().__init__()
            self.agent_id = agent_id

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.records: list[AgentRecord] = []
        self.selected = 0
        self._top = 0
        self._confirm: str | None = None
        self._now = time.time()

    @property
    def rows(self) -> int:
        """The number of rows the strip takes."""
        return min(len(self.records), MAX_ROWS)

    def show(self, records: list[AgentRecord], now: float) -> None:
        """Draws `records` for the wall-clock time `now`."""
        self.records = list(records)
        self._now = now
        self.selected = min(self.selected, max(len(records) - 1, 0))
        if self._confirm not in {record.agent_id for record in records}:
            self._confirm = None
        self._top = min(max(self._top, self.selected - MAX_ROWS + 1), self.selected)
        self.styles.height = self.rows
        self.display = bool(records)
        self.refresh()

    def render(self) -> Text:
        """Returns the visible rows."""
        text = Text(no_wrap=True, overflow="ellipsis")
        width = self.content_size.width
        for index in range(self._top, min(self._top + MAX_ROWS, len(self.records))):
            if index > self._top:
                text.append("\n")
            text.append_text(self._row(index, width))
        return text

    def _row(self, index: int, width: int) -> Text:
        record = self.records[index]
        chosen = index == self.selected
        row = Text(no_wrap=True, overflow="ellipsis")
        row.append("● ", style=DOTS[record.status])
        row.append(_fit(record.name, NAME_WIDTH) + "  ", style=f"bold {WARM if chosen else INK}")
        elapsed = _clock((record.ended_ts or self._now) - record.started_ts)
        if self._confirm == record.agent_id:
            row.append("delete this agent? press Delete again", style=f"bold {FAILED}")
            return row
        task_width = max(width - 2 - NAME_WIDTH - 2 - TIME_WIDTH - 2, 0)
        row.append(_fit(" ".join(record.task.split()), task_width), style=INK_DIM)
        row.append("  " + elapsed.rjust(TIME_WIDTH), style=INK_DIM)
        return row

    def on_click(self, event: Click) -> None:
        """Selects the clicked row and opens its agent."""
        index = self._top + event.y
        if 0 <= index < len(self.records):
            self.selected = index
            self._confirm = None
            self.refresh()
            self.post_message(self.Opened(self.records[index].agent_id))

    def on_blur(self, event: Blur) -> None:
        """Cancels a pending confirmation."""
        self._confirm = None
        self.refresh()

    def action_select(self, delta: int) -> None:
        """Moves the selection `delta` rows."""
        if self.records:
            self.selected = (self.selected + delta) % len(self.records)
            self._confirm = None
            self._top = min(max(self._top, self.selected - MAX_ROWS + 1), self.selected)
            self.refresh()

    def action_open(self) -> None:
        """Posts `Opened` for the selected row."""
        if self.records:
            self.post_message(self.Opened(self.records[self.selected].agent_id))

    def action_delete(self) -> None:
        """Asks for confirmation on the selected row, then posts `Deleted` on the second press."""
        if not self.records:
            return
        agent_id = self.records[self.selected].agent_id
        if self._confirm == agent_id:
            self._confirm = None
            self.post_message(self.Deleted(agent_id))
        else:
            self._confirm = agent_id
        self.refresh()

    def on_key(self, event: Key) -> None:
        """Cancels a pending confirmation on any key except Delete."""
        if event.key != "delete" and self._confirm is not None:
            self._confirm = None
            self.refresh()


def _fit(text: str, width: int) -> str:
    if cell_len(text) <= width:
        return text + " " * (width - cell_len(text))
    return text[: max(width - 1, 0)] + "…" * (width > 0)


def _clock(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"
