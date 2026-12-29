from dataclasses import dataclass

from jarvis.contracts import PartialTranscript, TurnProvisional
from jarvis.ui.entry import OWNER, Entry
from jarvis.ui.live_words import LiveWords
from jarvis.ui.slot import Slot


@dataclass(eq=False)
class Utterance(Slot):
    """One turn of the owner's, standing where it began.

    Its words show as `live` while he speaks, then as a provisional entry, then as the record.
    Words he drops leave; words he goes on from stay, and `live` then holds those after them.

    Attributes:
        key: The utterance id.
        live: The words being transcribed, after those of the entry.
        heard_until: The end of the provisional words while System 1 works on them.
        shown_until: The end of the words the entry keeps once he goes on from them.
        closed: Set once recorded or dropped, after which partial transcripts leave it as it is.
    """

    key: str = ""
    live: LiveWords | None = None
    heard_until: float | None = None
    shown_until: float | None = None
    closed: bool = False

    @property
    def awaits(self) -> bool:
        """Whether its entry holds words awaiting their record."""
        return self.entry is not None and self.entry.state in ("provisional", "received")

    def hear(self, partial: PartialTranscript) -> None:
        """Takes the latest partial transcript."""
        if not self.closed and self.heard_until is None:
            self.live = LiveWords.since(partial, self.shown_until)

    def provisional(self, turn: TurnProvisional) -> None:
        """Shows the words System 1 works on."""
        self.live = self.shown_until = None
        self.heard_until = turn.end_ts
        self.entry = Entry("turn", key=self.key, label=OWNER, words=turn.text, state="provisional")

    def withdraw(self, dropped: bool) -> None:
        """Removes dropped words; words he goes on from stay."""
        if dropped:
            self.live = None
            self.closed = True
            if self.awaits:
                self.entry = None
        elif self.heard_until is not None:
            self.shown_until = self.heard_until
        self.heard_until = None

    def close(self) -> None:
        """Ends the live words: the record holds them."""
        self.live = self.heard_until = self.shown_until = None
        self.closed = True
