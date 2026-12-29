from dataclasses import dataclass
from typing import Literal

from rich.text import Text

from jarvis.contracts import Correction
from jarvis.ui.latex_text import MarkdownWords

EntryState = Literal["provisional", "received", "live", "final"]


@dataclass(frozen=True)
class Entry:
    """One entry of a `Transcript`: a turn, a tool call or a line.

    A change makes a new `Entry`, so a view tells what changed by identity.

    Attributes:
        kind: A turn of a speaker, the block of a tool call, or a line of the system.
        key: The utterance id of a turn, the call id of a tool block; empty or 0 for neither.
        reply: The reply id of Jarvis's words and tool blocks.
        label: The speaker in the label column; empty under a block that carries the label.
        words: The words of a turn or line.
        corrections: The spans of `words` the lexicon replaced.
        state: A turn is his words awaiting their record (`provisional`, then `received` by
            System 1), Jarvis's words as they are spoken (`live`), or `final`.
        stamp: The `HH:MM` at the right of the first row.
        t_end: When a voice turn ended, in seconds, which lets the next turn join it.
        name: The header of a tool block.
        args: The arguments of the tool call.
        result: The result of the tool call.
        dim: Whether a line draws dim.
    """

    kind: Literal["turn", "tool", "line"]
    key: str | int = ""
    reply: str = ""
    label: str = ""
    words: str | Text | MarkdownWords = ""
    corrections: tuple[Correction, ...] = ()
    state: EntryState = "final"
    stamp: str = ""
    t_end: float | None = None
    name: str = ""
    args: str = ""
    result: str = ""
    dim: bool = False
