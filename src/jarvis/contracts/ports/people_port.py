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

    async def introduce(self, name: str, label: str | None = None) -> Person:
        """Gives the new name `name` to a new person, or to the unnamed voice labelled `label`.

        Returns:
            The named person.

        Raises:
            ValueError: `name` is already known, `label` already has a name, or no voice carries
                `label`; the message names the call that fits.
        """
        ...

    async def forget_person(self, name: str) -> bool:
        """Deletes the person named `name` and their voice profile.

        Returns:
            Whether a person of that name existed.
        """
        ...

    async def forget_voice(self, name: str) -> bool:
        """Deletes the voice profile of the person named `name` and keeps the person.

        Returns:
            Whether a person of that name exists.
        """
        ...

    async def correct_speaker(self, said_by: str | None, turns: list[TurnRecord]) -> int | None:
        """Moves the voiced `turns` and their clips to the stored person named `said_by`.

        With `said_by` None, the clips leave the people they were labelled as and the turns go
        to a new temporary guest of the conversation.

        Returns:
            The number of segments corrected, or None when nobody stored has that name.
        """
        ...

    async def settled(self, utterance_id: str) -> None:
        """Returns when every sentence of the utterance's final transcript is labelled."""
        ...

    def labels(self, utterance_id: str) -> list[SpeakerLabel]:
        """Returns the speaker labels of the utterance's segments, in segment order."""
        ...
