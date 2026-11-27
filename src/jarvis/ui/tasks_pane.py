from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Static

from jarvis.ui.agent_summary import plain_markdown, wrap_words
from jarvis.ui.agent_view import AgentView
from jarvis.ui.brief_block import BriefBlock
from jarvis.ui.palette import BG, FAILED, INK_DIM, WARM
from jarvis.ui.status_bar import MARGIN
from jarvis.ui.task_picker import TaskPicker
from jarvis.ui.task_row import HOVER
from jarvis.ui.transcript_view import LABEL_WIDTH
from jarvis.ui.turn_block import GAP, TurnBlock

TABLE_HINT = (
    "↑↓←→ select · enter or double-click opens · ctrl+o fold/unfold · del delete"
    " · ctrl+x interrupt · ctrl+k stop"
)
AGENT_HINT = "esc back · enter sends · ctrl+o fold/unfold · ctrl+x interrupt"


class TasksPane(Vertical):
    """The Tasks view: the `TaskPicker` with a hint line, or the open agent in its place.

    The table page holds the picker and a one-line hint naming the keys. The agent page holds a
    header line led by a `← Back` button, the `AgentView` and a hint naming Esc and the keys.
    `show_agent` swaps the pages and `hint` writes the line of the page that shows, a pending
    deletion drawing red.
    """

    DEFAULT_CSS = f"""
    TasksPane {{ height: 1fr; background: {BG}; padding: 1 {MARGIN}; }}
    TasksPane #table-page, TasksPane #agent-page {{ height: 1fr; }}
    TasksPane {{ align-horizontal: center; }}
    TasksPane #table-page {{ width: 1fr; }}
    TasksPane #agent-page {{ display: none; width: 1fr; max-width: 162; }}
    TasksPane #agent-now {{ height: auto; }}
    TasksPane #agent-brief {{ height: auto; margin-bottom: 1; }}
    TasksPane #agent-top {{ height: 1; margin-bottom: 1; }}
    TasksPane #agent-back {{ width: auto; min-width: 8; height: 1; background: {BG};
        color: {WARM}; text-style: bold; }}
    TasksPane #agent-back:hover {{ background: {HOVER}; }}
    TasksPane #agent-head {{ width: 1fr; height: 1; padding: 0 2; }}
    TasksPane .hint {{ height: auto; color: {INK_DIM}; margin-top: 1; }}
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
            with Horizontal(id="agent-top"):
                yield Button("← Back", id="agent-back", compact=True)
                yield Static("", id="agent-head")
            yield Static("", id="agent-now")
            yield BriefBlock("", id="agent-brief")
            yield self.agent_view
            yield Static(AGENT_HINT, id="agent-hint", classes="hint")

    def show_agent(self, opened: bool) -> None:
        """Shows the agent page when `opened`, the table page otherwise."""
        self.opened = opened
        self.query_one("#table-page").display = not opened
        self.query_one("#agent-page").display = opened

    def head(self, line: Text) -> None:
        """Writes the header line of the open agent."""
        for head in self.query("#agent-head").results(Static):
            head.update(line)

    def now(self, lines: list[tuple[str, str]]) -> None:
        """Writes the sticky block of the open agent: its latest thought and current action."""
        text = Text("\n".join(line for _, line in lines), style=INK_DIM)
        for now in self.query("#agent-now").results(Static):
            now.update(self._block("Now", text))

    def brief(self, text: str, unfolded: bool) -> None:
        """Writes the brief block of the open agent: one dim line, or every line when `unfolded`."""
        plain = plain_markdown(text)
        width = max(self.content_size.width - LABEL_WIDTH - GAP, 20)
        shown = plain if unfolded else " ".join(wrap_words(plain, width, 1))
        for brief in self.query("#agent-brief").results(BriefBlock):
            brief.update(self._block("Brief", Text(shown, style=INK_DIM)))

    @staticmethod
    def _block(label: str, words: Text) -> TurnBlock:
        return TurnBlock(label, INK_DIM, words, LABEL_WIDTH)

    def hint(self, warning: str | None) -> None:
        """Writes `warning` in red on the hint line of the shown page; None restores the keys."""
        for name, keys in (("table", TABLE_HINT), ("agent", AGENT_HINT)):
            for line in self.query(f"#{name}-hint").results(Static):
                line.update(Text(warning, style=f"bold {FAILED}") if warning else keys)
