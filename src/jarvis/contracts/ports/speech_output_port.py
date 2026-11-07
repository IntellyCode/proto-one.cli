from collections.abc import AsyncIterator
from typing import Protocol

from jarvis.contracts.literals import Lane
from jarvis.contracts.records.playback_cut import PlaybackCut
from jarvis.contracts.records.spoken_result import SpokenResult


class SpeechOutputPort(Protocol):
    """Speech synthesis and playback on the bridge and answer lanes."""

    async def say(self, chunks: AsyncIterator[str], lane: Lane, utterance_id: str) -> SpokenResult:
        """Speaks the streamed text chunks on `lane` and returns what was spoken."""
        ...

    async def play_clip(self, name: str, utterance_id: str) -> SpokenResult:
        """Plays the named prerecorded clip and returns what was spoken."""
        ...

    def stop(self) -> PlaybackCut | None:
        """Stops both lanes and returns where playback was cut, or None when nothing played."""
        ...

    def is_playing(self) -> bool:
        """Returns whether either lane is playing."""
        ...

    def current_clause_text(self) -> str | None:
        """Returns the text of the clause being played, or None when nothing plays."""
        ...
