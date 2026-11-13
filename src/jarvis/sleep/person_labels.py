from loguru import logger

from jarvis.contracts import Person, TurnRecord
from jarvis.memory.guest_letters import GuestLetters
from jarvis.memory.person_store import OWNER
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.ingest_extraction import IngestExtraction
from jarvis.sleep.marker_resolution import MarkerResolution
from jarvis.sleep.speaker_fix_draft import SpeakerFixDraft
from jarvis.sleep.stance_draft import StanceDraft
from jarvis.sleep.turn_speaker_fix import TurnSpeakerFix

type Labelled = FactDraft | StanceDraft | MarkerResolution


class PersonLabels:
    """Validates the person labels of an ingest reply against the people who spoke in a transcript.

    A transcript names its speakers `[Person: <name>]` and `[Guest <n>]`; the owner is the speaker
    of every turn without a person. A person absent from the stored people reads `Guest A`,
    `Guest B` and on, as the transcript letters them. A reply label is a speaker label of the
    transcript, compared without case, and becomes that person's id. A label outside the
    transcript's speakers becomes None and is logged. `visibility` is `private` when the reply
    says so and `shared` for every other reply; a private memory with no valid subject concerns
    its speaker. A person a speaker correction names by stored name becomes a label too.

    Args:
        owner: The owner's name.
        turns: The turns of the conversation.
        persons: The stored people, which name the speakers of `turns`.
    """

    def __init__(self, owner: str, turns: list[TurnRecord], persons: list[Person]) -> None:
        by_id = {person.person_id: person for person in persons}
        letters = GuestLetters()
        seen: set[str] = set()
        self._ids = {_key(owner): OWNER}
        for turn in turns:
            if turn.speaker != "user":
                continue
            person_id = turn.person_id or OWNER
            if person_id == OWNER or person_id in seen:
                continue
            seen.add(person_id)
            person = by_id.get(person_id)
            label = (
                f"Guest {letters.letter(person_id)}"
                if person is None
                else person.name or f"Guest {person.guest_number}"
            )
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

    def corrected(
        self,
        drafts: list[SpeakerFixDraft],
        turns: list[TurnRecord],
        persons: list[Person],
    ) -> list[TurnSpeakerFix]:
        """Returns the user turns that `drafts` move to another person, in draft order.

        A speaker resolves through the transcript labels and then the stored names; a speaker
        resolved by stored name joins the labels, so the reply's items may name that person.
        The first correction of a turn wins. A draft outside the user turns or naming nobody
        stored is logged and left out.
        """
        user_turns = {turn.turn_id: turn for turn in turns if turn.speaker == "user"}
        names = {_key(person.name): person.person_id for person in persons if person.name}
        fixes: dict[str, TurnSpeakerFix] = {}
        for draft in drafts:
            turn = user_turns.get(draft.turn_id)
            if turn is None:
                logger.info(
                    "Speaker correction of {} dropped: {}",
                    draft.turn_id,
                    "no user turn of the conversation",
                )
                continue
            key = _key(draft.speaker)
            person_id = self._ids.get(key) or names.get(key)
            if person_id is None:
                logger.info(
                    "Speaker correction of {} dropped: {}", draft.turn_id, "names nobody stored"
                )
                continue
            self._ids.setdefault(key, person_id)
            previous = turn.person_id or OWNER
            if draft.turn_id in fixes or previous == person_id:
                continue
            fixes[draft.turn_id] = TurnSpeakerFix(
                turn_id=draft.turn_id, from_person_id=previous, to_person_id=person_id
            )
            logger.info(
                "Speaker of {} corrected from {} to {}", draft.turn_id, previous, person_id
            )
            logger.debug("Speaker correction of {}: {}", draft.turn_id, draft.reason)
        return list(fixes.values())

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
