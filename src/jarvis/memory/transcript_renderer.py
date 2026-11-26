from typing import TYPE_CHECKING

from jarvis.contracts import SignalLine, TurnRecord
from jarvis.signals.signal_renderer import SignalRenderer

if TYPE_CHECKING:
    from jarvis.personality.owner_name import OwnerName

TYPED = "(typed at the keyboard)"


class TranscriptRenderer:
    """Renders turns as text for a pass that reads a conversation.

    Transcripts are paradigm lines written through `SignalRenderer`. The owner's lines carry the
    label of `owner` at each render.
    """

    def __init__(self, owner: "OwnerName") -> None:
        self._owner = owner
        self._signals = SignalRenderer()

    def render(self, turns: list[TurnRecord], with_ids: bool = True) -> str:
        """Returns one paradigm line per turn, its text opened by `[<turn_id>] ` with `with_ids`.

        A user turn reads `[Person: <owner>]: <text>`, its text opened by `(typed at the
        keyboard)` when it was typed; an assistant turn reads `[Said aloud]: <text>`.
        """
        lines = []
        for turn in turns:
            text = turn.text
            if turn.speaker == "user" and turn.channel == "text":
                text = f"{TYPED} {text}"
            if with_ids:
                text = f"[{turn.turn_id}] {text}"
            if turn.speaker == "assistant":
                lines.append(SignalLine(tag="Said aloud", label=None, text=text))
            else:
                lines.append(SignalLine(tag="Person", label=self._owner.label, text=text))
        return self._signals.render(lines)
