from dataclasses import dataclass, replace
from typing import Literal

from rich.text import Text

from jarvis.contracts import Correction
from jarvis.ui.latex_text import MarkdownWords

OWNER = "You"
JARVIS = "Jarvis"
JOIN_GAP_S = 5.0

EntryState = Literal["provisional", "received", "live", "final"]


@dataclass(frozen=True)
class Entry:
    """One entry as a view draws it: a turn, a tool block or a line of the system.

    Attributes:
        kind: A turn of a speaker, the block of a tool call, or a line of the system.
        key: The utterance id of a turn, the call id of a tool block; empty or 0 for neither.
        label: The speaker in the label column; empty under a block that carries the label.
        words: The words of a turn or line.
        corrections: The spans of `words` the lexicon replaced.
        state: A turn is his words awaiting their record (`provisional`, then `received` by
            System 1), Jarvis's words as they are spoken (`live`), or `final`.
        stamp: The `HH:MM` at the right of the first row.
        t_start: When a voice turn started, in seconds.
        t_end: When a voice turn ended, in seconds.
        name: The header of a tool block.
        args: The arguments of the tool call.
        result: The result of the tool call.
    """

    kind: Literal["turn", "tool", "line"]
    key: str | int = ""
    label: str = ""
    words: str | Text | MarkdownWords = ""
    corrections: tuple[Correction, ...] = ()
    state: EntryState = "final"
    stamp: str = ""
    t_start: float | None = None
    t_end: float | None = None
    name: str = ""
    args: str = ""
    result: str = ""

    def continues(self, above: "Entry") -> bool:
        """Whether this voice turn starts within `JOIN_GAP_S` of `above`, the same speaker's."""
        return (
            self.kind == above.kind == "turn"
            and above.state == "final"
            and self.label == above.label
            and self.t_start is not None
            and above.t_end is not None
            and self.t_start - above.t_end < JOIN_GAP_S
        )

    def joined(self, above: "Entry") -> "Entry":
        """Returns `above` and this turn as one, under the time of `above`."""
        offset = len(above.words) + 1
        moved = [
            c.model_copy(update={"start": c.start + offset, "end": c.end + offset})
            for c in self.corrections
        ]
        return replace(
            above,
            key=self.key,
            words=f"{above.words} {self.words}",
            corrections=(*above.corrections, *moved),
            t_end=self.t_end,
        )
