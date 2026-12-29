from dataclasses import replace

from jarvis.contracts import ClauseStarted
from jarvis.speech.joined_text import joined_text
from jarvis.ui.entry import JARVIS, Entry
from jarvis.ui.slot import Slot
from jarvis.ui.transcript_printer import TranscriptPrinter


class Reply:
    """One reply of Jarvis's: its words as they are spoken, and a block for each tool call.

    The blocks of calls made before the first clause stand above the words, the others below.
    A reply that opens with a call carries its label on that block, and its words follow without
    one. A reply with blocks draws apart from the turn above.
    """

    def __init__(self, key: str, chars_per_s: float) -> None:
        """Holds a reply that has shown nothing.

        Args:
            key: The reply id.
            chars_per_s: The speaking rate, which times a clause of unknown length.
        """
        self._key = key
        self._chars_per_s = chars_per_s
        self._printer = TranscriptPrinter()
        self._before: list[Slot] = []
        self._words: Entry | None = None
        self._after: list[Slot] = []
        self._spoken: list[str] = []
        self._clauses: list[tuple[str, float, float | None]] = []

    @property
    def opens(self) -> bool:
        """Whether the next entry of the reply is its first."""
        return not self._before and self._words is None

    def call(self, block: Slot) -> None:
        """Places the block of a tool call."""
        (self._before if self._words is None else self._after).append(block)

    def clause(self, clause: ClauseStarted, stamp: str, now: float) -> None:
        """Starts showing `clause`, whose playback began at `now`."""
        self._clauses = [
            (text, started, now - started if seconds is None else seconds)
            for text, started, seconds in self._clauses
        ]
        self._clauses.append((clause.text, now, clause.seconds))
        if self._words is None or self._words.state != "live":
            label = "" if self._before else JARVIS
            self._words = Entry("turn", key=self._key, label=label, state="live", stamp=stamp)

    def reveal(self, now: float) -> bool:
        """Shows the words spoken by `now`; returns whether they changed."""
        current = self._printer.revealed(self._clauses, now, self._chars_per_s)
        words = joined_text([text for text in (*self._spoken, current) if text])
        live = self._words
        if live is None or live.state != "live" or not words or live.words == words:
            return False
        self._words = replace(live, words=words)
        return True

    def hush(self, now: float) -> None:
        """Keeps the words spoken by `now`, where playback ended."""
        self.reveal(now)
        self._spoken.append(self._printer.revealed(self._clauses, now, self._chars_per_s))
        self._clauses.clear()

    def record(self, turn: Entry) -> None:
        """Takes the record of the reply; a record without words keeps the words heard."""
        self._spoken.clear()
        self._clauses.clear()
        if turn.words:
            if self._before:
                turn = replace(turn, label="", stamp="", t_end=None)
            if self._before or self._after:
                turn = replace(turn, t_start=None)
            self._words = turn
        elif self._words is not None:
            self._words = replace(self._words, state="final") if self._words.words else None

    def entries(self) -> list[Entry]:
        """Returns its blocks and words in the order a view draws them."""
        words = self._words
        shown = [] if words is None or not words.words else [words]
        return [
            *(block.entry for block in self._before),
            *shown,
            *(block.entry for block in self._after),
        ]
