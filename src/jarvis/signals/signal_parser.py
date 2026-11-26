import re
from typing import get_args

from jarvis.contracts import SignalLine, SignalTag
from jarvis.signals.signal_renderer import HEADS

LABELLED = ("Person", "Guest", "Approval", "Session", "Agent")
SIGNAL_TAGS = [tag for tag in get_args(SignalTag) if tag not in LABELLED]
TAGS_BY_HEAD = {HEADS.get(tag, tag): tag for tag in SIGNAL_TAGS}
LINE = re.compile(
    r"^\[(?:Person: (?P<person>[^\]]+)|Guest (?P<guest>\d+)|Approval (?P<approval>[^\]]+)|"
    r"Session (?P<session>[^\]]+)|Agent (?P<agent>[^\]]+)|"
    r"(?P<head>"
    + "|".join(re.escape(head) for head in TAGS_BY_HEAD)
    + r"))\]: ?(?P<text>.*)$"
)


class SignalParser:
    """Parses paradigm text and stored history back into `SignalLine` records.

    A row that opens with a known tag starts a new line; every following row without a tag
    continues that line's text. Rows before the first tagged row belong to no line and are
    skipped. Text that `SignalRenderer` wrote parses back to the records it rendered.
    """

    def parse(self, text: str) -> list[SignalLine]:
        """Returns the signal lines of `text`, in order."""
        lines: list[SignalLine] = []
        for row in text.split("\n"):
            match = LINE.match(row)
            if match:
                lines.append(_line(match))
            elif lines:
                lines[-1].text += f"\n{row}"
        return lines


def _line(match: re.Match[str]) -> SignalLine:
    if match["person"] is not None:
        return SignalLine(tag="Person", label=match["person"], text=match["text"])
    if match["guest"] is not None:
        return SignalLine(tag="Guest", label=match["guest"], text=match["text"])
    if match["approval"] is not None:
        return SignalLine(tag="Approval", label=match["approval"], text=match["text"])
    if match["session"] is not None:
        return SignalLine(tag="Session", label=match["session"], text=match["text"])
    if match["agent"] is not None:
        return SignalLine(tag="Agent", label=match["agent"], text=match["text"])
    return SignalLine(tag=TAGS_BY_HEAD[match["head"]], label=None, text=match["text"])
