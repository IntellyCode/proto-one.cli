from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Static

from jarvis.ui.action_bar import ActionBar
from jarvis.ui.agent_view import AgentView
from jarvis.ui.palette import BG, INK_DIM
from jarvis.ui.status_bar import MARGIN
from jarvis.ui.task_cards import FAILED, TaskCards

TABLE_HINT = "↑↓←→ select · enter open · i interrupt · s stop · r resume · del delete"
AGENT_HINT = "esc back · ctrl+x interrupt · ctrl+k stop · ctrl+e resume · ctrl+o fold tools"
AGENT_OPERATIONS = ("interrupt", "stop", "resume", "delete")


class TasksPane(Vertical):
    """The Tasks view: the `TaskCards` with its buttons and hint, or the open agent in its place.

    The table page holds the table, the `ActionBar` of the five operations and a one-line hint
    naming the keys. The agent page holds a header row (the agent's line and the bar of
    `AGENT_OPERATIONS`), the `AgentView` and a hint naming Esc and the keys. `show_agent` swaps
    the pages and `hint` writes the line of the page that shows, a pending deletion drawing red.
    """

    DEFAULT_CSS = f"""
    TasksPane {{ height: 1fr; background: {BG}; padding: 1 {MARGIN}; }}
    TasksPane #table-page, TasksPane #agent-page {{ height: 1fr; }}
    TasksPane #agent-page {{ display: none; }}
    TasksPane .bar-row {{ height: 1; margin: 1 0; }}
    TasksPane #agent-head {{ width: 1fr; height: 1; }}
    TasksPane .hint {{ height: 1; color: {INK_DIM}; }}
    """

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.table = TaskCards(id="task-table")
        self.table_bar = ActionBar(id="table-bar")
        self.agent_view = AgentView(id="agent")
        self.agent_bar = ActionBar(AGENT_OPERATIONS, id="agent-bar")
        self.opened = False

    def compose(self) -> ComposeResult:
        """Yields the table page and the agent page."""
        with Vertical(id="table-page"):
            yield self.table
            with Horizontal(classes="bar-row"):
                yield self.table_bar
            yield Static(TABLE_HINT, id="table-hint", classes="hint")
        with Vertical(id="agent-page"):
            with Horizontal(classes="bar-row"):
                yield Static("", id="agent-head")
                yield self.agent_bar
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
