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

    async def keep(self, text: str) -> None:
        """Renders `text` once and keeps its clip.

        A clause whose text equals `text` plays the kept clip.
        """
        ...

    def stop(self) -> PlaybackCut | None:
        """Stops playback and returns where the utterance being spoken was cut.

        Returns None when every clause of that utterance has played all its samples and its feed
        has ended, and before its first sample plays.
        """
        ...

    def is_playing(self) -> bool:
        """Returns whether either lane plays: samples reach the device now."""
        ...

    def speaking(self) -> bool:
        """Returns whether an utterance is open.

        The utterance is open from `say()` until its result, its error or its cancel. Every
        decision whether Jarvis is speaking reads this answer.
        """
        ...

    def audio_started(self) -> bool:
        """Returns whether the open utterance has played its first sample.

        The pause recorder's censor reads this answer.
        """
        ...

    def unplayed_s(self) -> float:
        """Returns the seconds of audio still to play.

        Every clause not yet played, queued or waiting for synthesis, counts its characters at
        the engine's speaking rate.
        """
        ...

    def current_clause_text(self) -> str | None:
        """Returns the text of the clause being played, or None when nothing plays."""
        ...

    def current_clause_progress(self) -> tuple[str, float] | None:
        """Returns the text of the clause being played and the fraction of it played.

        Returns None between clauses and for a clause that waits for more audio.
        """
        ...
