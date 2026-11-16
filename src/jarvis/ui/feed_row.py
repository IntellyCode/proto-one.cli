import json
import re
from dataclasses import dataclass

from rich.console import RenderableType
from rich.table import Table
from rich.text import Text

from jarvis.contracts import WorkerStream
from jarvis.ui.palette import INK, INK_DIM, STEEL, WARM

LABEL_WIDTH = 10
JARVIS = "Jarvis"
YOU = "You"
LEAD_TAG = "[Lead]"
TOOL_PREFIX = "mcp__jarvis__"
AGENT_PREFIX = "Agent · "
FENCE = re.compile(r"^```[a-zA-Z]*\s*(.*?)\s*```$", re.DOTALL)
NAME_INK = {JARVIS: STEEL, YOU: WARM}


@dataclass(frozen=True)
class FeedRow:
    """One row of the worker conversation: a speaker name and its text.

    A row with an empty `name` and `dim` set is a tool-call line drawn grey. The names `Jarvis`
    and `You` draw in the colours of the main transcript.
    """

    name: str
    text: str
    dim: bool = False

    @classmethod
    def of(cls, entry: WorkerStream) -> "FeedRow | None":
        """Returns the row of a stream entry, or `None` for a tool result.

        A query the worker took up reads as Jarvis without its `[Lead]` tag. The worker's text
        reads as the `speech` of its JSON reply, or as the plain text of a reply in other
        form. A tool call reads as the tool's short name, and a sub-agent's launch as `Agent · `
        and its description. An entry without text has no row.
        """
        row = cls._of(entry)
        return row if row and row.text else None

    @classmethod
    def _of(cls, entry: WorkerStream) -> "FeedRow | None":
        match entry.kind:
            case "result":
                return None
            case "call":
                return cls("", entry.text.split()[0].removeprefix(TOOL_PREFIX), dim=True)
            case "agent":
                return cls("", f"{AGENT_PREFIX}{entry.text}", dim=True)
            case "prompt":
                return cls(JARVIS, entry.text.removeprefix(LEAD_TAG).strip())
            case _:
                return cls(JARVIS, _speech(entry.text))

    def render(self) -> RenderableType:
        """Returns the two-column grid of the row: name, then text."""
        grid = Table.grid(expand=True, padding=(0, 2, 0, 0))
        grid.add_column(width=LABEL_WIDTH, overflow="fold")
        grid.add_column(ratio=1, overflow="fold")
        ink = INK_DIM if self.dim else INK
        grid.add_row(
            Text(self.name, style=f"bold {NAME_INK.get(self.name, INK_DIM)}"),
            Text(self.text, style=ink),
        )
        return grid


def _speech(text: str) -> str:
    body = text.strip()
    fenced = FENCE.match(body)
    if fenced:
        body = fenced.group(1)
    try:
        reply = json.loads(body)
    except ValueError:
        return text.strip()
    if isinstance(reply, dict):
        return str(reply.get("speech") or "").strip()
    return text.strip()
