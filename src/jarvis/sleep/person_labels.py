from loguru import logger

from jarvis.contracts import Person, TurnRecord
from jarvis.memory.person_store import OWNER
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.ingest_extraction import IngestExtraction
from jarvis.sleep.marker_resolution import MarkerResolution
from jarvis.sleep.stance_draft import StanceDraft

type Labelled = FactDraft | StanceDraft | MarkerResolution


class PersonLabels:
    """Validates the person labels of an ingest reply against the people who spoke in a transcript.

    A transcript names its speakers `[Person: <name>]` and `[Guest <n>]`; the owner is the speaker
    of every turn without a person. A reply label is a speaker label of the transcript, compared
    without case, and becomes that person's id. A label outside the transcript's speakers becomes
    None and is logged. `visibility` is `private` when the reply says so and `shared` otherwise; a
    private memory with no valid subject concerns its speaker.

    Args:
        owner: The owner's name.
        turns: The turns of the conversation.
        persons: The stored people, which name the speakers of `turns`.
    """

    def __init__(self, owner: str, turns: list[TurnRecord], persons: list[Person]):
        by_id = {person.person_id: person for person in persons}
        present = {turn.person_id or OWNER for turn in turns if turn.speaker == "user"}
        self._ids = {_key(owner): OWNER}
        for person_id in present - {OWNER}:
            person = by_id[person_id]
            label = person.name or f"Guest {person.guest_number}"
            self._ids[_key(label)] = person_id

    def validated(self, extraction: IngestExtraction) -> IngestExtraction:
        """Returns `extraction` with the labels of its facts, stances and markers as person ids."""
        return extraction.model_copy(
            update={
                "facts": [self._stamped(draft) for draft in extraction.facts],
                "stances": [self._stamped(draft) for draft in extraction.stances],
                "markers": [self._stamped(resolution) for resolution in extraction.markers],
            }
        )

    def _stamped[T: Labelled](self, item: T) -> T:
        speaker = self._person_id(item.speaker_id)
        subject = self._person_id(item.subject_id)
        private = item.visibility == "private"
        return item.model_copy(
            update={
                "speaker_id": speaker,
                "subject_id": (subject or speaker) if private else subject,
                "visibility": "private" if private else "shared",
            }
        )

    def _person_id(self, label: str | None) -> str | None:
        if label is None:
            return None
        person_id = self._ids.get(_key(label))
        if person_id is None:
            logger.warning("Ingest reply names {}, who did not speak in the conversation", label)
        return person_id


def _key(label: str) -> str:
    return label.strip().casefold()
