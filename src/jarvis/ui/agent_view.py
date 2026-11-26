import json
from typing import Any

from rich.text import Text

from jarvis.contracts import AgentEntry, AgentRecord
from jarvis.ui.agent_strip import DOTS
from jarvis.ui.palette import INK_DIM, WARM
from jarvis.ui.transcript_view import JARVIS, LABEL_WIDTH, TranscriptView

OWNER = "You"
NESTED = "↳ "
RUNNING = "(running)"
ARGUMENT_LIMIT = 200


class AgentView(TranscriptView):
    """The live view of one agent, shown in place of the transcript.

    `show` clears the pane and draws the agent's entries; `add_entry` appends one more. The
    labels are the agent's name for its texts, `You` for the owner's messages and `Jarvis` for
    the messages of System 1. A tool call is a collapsed block of the transcript's kind that
    shows `(running)` until its result arrives and then the result. The entries of the agent's
    own sub-agents draw indented under `↳`: their texts as dim lines and their tool calls as
    blocks. An entry already drawn from the list `show` received is skipped when its
    `AgentOutput` arrives afterwards.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.agent_name = ""
        self._known: list[AgentEntry] = []
        self._calls: dict[str, int] = {}

    def show(self, record: AgentRecord, entries: list[AgentEntry]) -> None:
        """Replaces the pane's content with the conversation `entries` of the agent `record`."""
        self.agent_name = record.name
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
        nested = entry.parent is not None
        match entry.kind:
            case "text" if nested:
                self.add(Text(" " * (LABEL_WIDTH + 2) + NESTED + entry.text, style=INK_DIM))
            case "text":
                self.add_turn(self.agent_name, entry.text)
            case "message":
                label = OWNER if entry.sender == "owner" else JARVIS
                self.add_turn(label, entry.text)
            case "tool_call":
                prefix = NESTED if nested else ""
                self.add_tool(f"{prefix}{entry.tool}", _arguments(entry), RUNNING)
                self._calls[entry.call_id] = self._next_tool - 1
            case "tool_result":
                self._finish(entry)

    def _finish(self, entry: AgentEntry) -> None:
        number = self._calls.pop(entry.call_id, None)
        if number is None:
            return
        for index, held in enumerate(self._entries):
            if held[:2] == ("tool", number):
                self._entries[index] = (*held[:4], entry.text, held[5])
        self._replay(lambda label, _: label)


def _arguments(entry: AgentEntry) -> str:
    text = json.dumps(entry.arguments or {}, ensure_ascii=False)
    return text[:ARGUMENT_LIMIT]


def header(record: AgentRecord) -> Text:
    """Returns the header line of the view of `record`: its name, status, model and task."""
    line = Text(no_wrap=True, overflow="ellipsis")
    line.append("● ", style=DOTS[record.status])
    line.append(record.name, style=f"bold {WARM}")
    line.append(f"  {record.status} · {record.model} {record.effort} · ", style=INK_DIM)
    line.append(" ".join(record.task.split()), style=INK_DIM)
    return line
