import json
from typing import Any

from rich.text import Text

from jarvis.contracts import AgentEntry, AgentRecord
from jarvis.ui.latex_text import MarkdownWords
from jarvis.ui.palette import INK_DIM, WARM
from jarvis.ui.task_row import DOTS, clock
from jarvis.ui.transcript_view import JARVIS, TranscriptView

OWNER = "You"
RUNNING = "(running)"
ARGUMENT_LIMIT = 200


class AgentView(TranscriptView):
    """The live view of one agent, shown in place of the transcript.

    `show` clears the pane and draws the agent's entries; `add_entry` appends one more. The
    labels are the agent's core label (`Core N`) for its texts, `You` for the owner's messages
    and `Jarvis` for the messages of System 1. The agent's text draws as markdown with its LaTeX
    formulas as Unicode (`MarkdownWords`); the owner's and Jarvis's lines are plain text. A tool
    call is a collapsed block of the transcript's kind that shows `(running)` until its result
    arrives and then the result. An entry already drawn from the list `show` received is
    skipped when its `AgentOutput` arrives afterwards. The page around the view leads its header
    line with a compact `← Back` button in WARM, whose click returns to the Tasks picker as Esc
    does.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.agent_name = ""
        self._known: list[AgentEntry] = []
        self._calls: dict[str, int] = {}

    def show(self, label: str, entries: list[AgentEntry]) -> None:
        """Replaces the pane's content with the conversation `entries` of the agent `label`."""
        self.agent_name = label
        self.clear()
        self._entries.clear()
        self.printed.clear()
        self._calls.clear()
        self._selected = None
        self._next_tool = 0
        self._known = list(entries)
        for entry in entries:
            self._draw(entry)

    def add_entry(self, entry: AgentEntry) -> None:
        """Appends `entry` unless `show` drew it already."""
        if entry in self._known:
            self._known.remove(entry)
            return
        self._draw(entry)

    def _draw(self, entry: AgentEntry) -> None:
        match entry.kind:
            case "text":
                self.add_turn(self.agent_name, MarkdownWords(entry.text))
            case "message":
                label = OWNER if entry.sender == "owner" else JARVIS
                self.add_turn(label, entry.text)
            case "tool_call":
                self._calls[entry.call_id] = self.add_tool(
                    entry.tool or "", _arguments(entry), RUNNING
                )
            case "tool_result":
                self._finish(entry)

    def _finish(self, entry: AgentEntry) -> None:
        number = self._calls.pop(entry.call_id, None)
        if number is None:
            return
        self.set_tool_result(number, entry.text)


def _arguments(entry: AgentEntry) -> str:
    text = json.dumps(entry.arguments or {}, ensure_ascii=False)
    return text[:ARGUMENT_LIMIT]


def header(record: AgentRecord, now: float) -> Text:
    """Returns the header line of the view of `record`: core label, name, status, model, time."""
    line = Text(no_wrap=True, overflow="ellipsis")
    line.append("● ", style=DOTS[record.status])
    line.append(record.label, style=f"bold {WARM}")
    parts = [record.status, record.model, clock((record.ended_ts or now) - record.started_ts)]
    if record.core is not None:
        parts.insert(0, record.name)
    line.append("".join(f" · {part}" for part in parts), style=INK_DIM)
    return line
