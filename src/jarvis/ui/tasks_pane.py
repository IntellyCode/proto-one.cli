from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Static

from jarvis.ui.agent_view import AgentView
from jarvis.ui.palette import BG, INK_DIM
from jarvis.ui.status_bar import MARGIN
from jarvis.ui.task_picker import TaskPicker
from jarvis.ui.task_row import FAILED

TABLE_HINT = (
    "↑↓ select · enter or click opens · ←→ fold · r resume · del delete"
    " · ctrl+x interrupt · ctrl+k stop"
)
AGENT_HINT = (
    "esc back · enter sends · ctrl+e resume · ctrl+x interrupt · ctrl+k stop"
    " · ctrl+o fold tools"
)


class TasksPane(Vertical):
    """The Tasks view: the `TaskPicker` with a hint line, or the open agent in its place.

    The table page holds the picker and a one-line hint naming the keys. The agent page holds a
    header line, the `AgentView` and a hint naming Esc and the keys. `show_agent` swaps the pages
    and `hint` writes the line of the page that shows, a pending deletion drawing red.
    """

    DEFAULT_CSS = f"""
    TasksPane {{ height: 1fr; background: {BG}; padding: 1 {MARGIN}; }}
    TasksPane #table-page, TasksPane #agent-page {{ height: 1fr; }}
    TasksPane #agent-page {{ display: none; }}
    TasksPane #agent-head {{ height: 1; margin-bottom: 1; }}
    TasksPane .hint {{ height: 1; color: {INK_DIM}; margin-top: 1; }}
    """

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.table = TaskPicker(id="task-table")
        self.agent_view = AgentView(id="agent")
        self.opened = False

    def compose(self) -> ComposeResult:
        """Yields the table page and the agent page."""
        with Vertical(id="table-page"):
            yield self.table
            yield Static(TABLE_HINT, id="table-hint", classes="hint")
        with Vertical(id="agent-page"):
            yield Static("", id="agent-head")
            yield self.agent_view
            yield Static(AGENT_HINT, id="agent-hint", classes="hint")

    def show_agent(self, opened: bool) -> None:
        """Shows the agent page when `opened`, the table page otherwise."""
        self.opened = opened
        self.query_one("#table-page").display = not opened
        self.query_one("#agent-page").display = opened

    def head(self, line: Text) -> None:
        """Writes the header line of the open agent."""
        self.query_one("#agent-head", Static).update(line)

    def hint(self, warning: str | None) -> None:
        """Writes `warning` in red on the hint line of the shown page; None restores the keys."""
        for name, keys in (("table", TABLE_HINT), ("agent", AGENT_HINT)):
            for line in self.query(f"#{name}-hint").results(Static):
                line.update(Text(warning, style=f"bold {FAILED}") if warning else keys)
