from typing import Protocol

from jarvis.contracts.records.person import Person
from jarvis.contracts.records.speaker_label import SpeakerLabel
from jarvis.contracts.records.turn_record import TurnRecord


class PeoplePort(Protocol):
    """Who is speaking and who is present, as seen by the brain, the turns and the lexicon."""

    @property
    def roster(self) -> list[Person]:
        """Returns the people present in the current conversation."""
        ...

    async def introduce(self, label: str, name: str) -> Person:
        """Gives the voice labelled `label` the name `name` and keeps it as a permanent guest.

        Returns:
            The named person.
        """
        ...

    async def forget_person(self, name: str) -> bool:
        """Deletes the person named `name` and their voice profile.

        Returns:
            Whether a person of that name existed.
        """
        ...

    async def correct_speaker(self, said_by: str, turns: list[TurnRecord]) -> int | None:
        """Records that the person named `said_by` spoke each of the voiced `turns`.

        Returns:
            The number of segments corrected, or None when nobody stored has that name.
        """
        ...

    def labels(self, utterance_id: str) -> list[SpeakerLabel]:
        """Returns the speaker labels of the utterance's segments, in segment order."""
        ...
