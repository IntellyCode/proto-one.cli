from collections.abc import AsyncIterator
from typing import Protocol

from jarvis.contracts.records.playback_cut import PlaybackCut
from jarvis.contracts.records.spoken_clause import SpokenClause
from jarvis.contracts.records.spoken_result import SpokenResult


class SpeechOutputPort(Protocol):
    """Speech synthesis and playback on the answer lane."""

    async def say(
        self, clauses: AsyncIterator[SpokenClause], utterance_id: str
    ) -> SpokenResult:
        """Speaks the clauses on their lanes and returns what was spoken."""
        ...

    def stop(self) -> PlaybackCut | None:
        """Stops playback and returns where it was cut, or None when nothing played."""
        ...

    def is_playing(self) -> bool:
        """Returns whether either lane is playing."""
        ...

    def current_clause_text(self) -> str | None:
        """Returns the text of the clause being played, or None when nothing plays."""
        ...

    def current_clause_progress(self) -> tuple[str, float] | None:
        """Returns the text of the clause being played and the fraction of it played.

        Returns None between clauses.
        """
        ...
