from jarvis.contracts import Person
from jarvis.memory.person_store import OWNER
from jarvis.sleep.ingest_extraction import IngestExtraction
from jarvis.sleep.person_labels import PersonLabels
from jarvis.sleep.speaker_fix_draft import SpeakerFixDraft
from jarvis.sleep.turn_speaker_fix import TurnSpeakerFix
from tests.contracts.samples import TS
from tests.memory.samples import turn
from tests.sleep.samples import extraction, fact


def test_an_unknown_person_reads_as_the_transcripts_guest_letter():
    turns = [
        turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="PN-X"),
        turn("T-2", "C-1", 2.0, "Hi.", speaker="user", person_id="PN-Y"),
    ]
    reply = IngestExtraction.model_validate(
        extraction(
            facts=[
                {**fact("A first fact."), "speaker_id": "Guest A"},
                {**fact("A second fact."), "speaker_id": "Guest B"},
            ]
        )
    )
    stamped = PersonLabels("Denis", turns, []).validated(reply)
    assert [draft.speaker_id for draft in stamped.facts] == ["PN-X", "PN-Y"]


VARGA = Person(person_id="PN-L", name="Varga", guest_number=1, created_ts=TS,
               last_spoken_ts=None)
GUEST = Person(person_id="PN-G", name=None, guest_number=2, created_ts=TS,
               last_spoken_ts=None)
MAYA = Person(person_id="PN-M", name="Maya", guest_number=None, created_ts=TS,
              last_spoken_ts=None)


def labelled_fact(text: str, **fields: str | None) -> dict:
    return {**fact(text), **fields}


def fix(turn_id: str, speaker: str) -> SpeakerFixDraft:
    return SpeakerFixDraft(turn_id=turn_id, speaker=speaker, reason="That was me.")


def stamped(turns, persons, reply) -> IngestExtraction:
    return PersonLabels("Denis", turns, persons).validated(
        IngestExtraction.model_validate(reply)
    )


def test_a_speaker_label_becomes_that_persons_id_without_case():
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="PN-L")]
    reply = extraction(facts=[labelled_fact("A fact.", speaker_id="vArGa")])
    assert stamped(turns, [VARGA], reply).facts[0].speaker_id == "PN-L"


def test_the_owner_name_maps_to_the_owner_id():
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id=None)]
    reply = extraction(facts=[labelled_fact("A fact.", speaker_id="Denis")])
    assert stamped(turns, [], reply).facts[0].speaker_id == OWNER


def test_a_guest_label_maps_to_the_guest_id():
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="PN-G")]
    reply = extraction(facts=[labelled_fact("A fact.", speaker_id="Guest 2")])
    assert stamped(turns, [GUEST], reply).facts[0].speaker_id == "PN-G"


def test_a_private_memory_without_a_valid_subject_concerns_its_speaker():
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="PN-L")]
    reply = extraction(
        facts=[labelled_fact("A fact.", speaker_id="Varga", subject_id=None,
                             visibility="private")]
    )
    draft = stamped(turns, [VARGA], reply).facts[0]
    assert draft.speaker_id == "PN-L"
    assert draft.subject_id == "PN-L"
    assert draft.visibility == "private"


def test_a_correction_to_a_transcript_speaker_maps_to_their_id():
    turns = [
        turn("T-1", "C-1", 1.0, "Hello.", speaker="user"),
        turn("T-2", "C-1", 2.0, "A line of mine.", speaker="user", person_id="PN-L"),
    ]
    labels = PersonLabels("Denis", turns, [VARGA])
    assert labels.corrected([fix("T-1", "vArGa")], turns, [VARGA]) == [
        TurnSpeakerFix(turn_id="T-1", from_person_id=OWNER, to_person_id="PN-L")
    ]


def test_a_correction_to_a_stored_person_absent_from_the_transcript_maps_by_name():
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user")]
    labels = PersonLabels("Denis", turns, [MAYA])
    assert labels.corrected([fix("T-1", "maya")], turns, [MAYA]) == [
        TurnSpeakerFix(turn_id="T-1", from_person_id=OWNER, to_person_id="PN-M")
    ]


def test_a_person_named_by_a_correction_becomes_a_label_for_the_items():
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user")]
    labels = PersonLabels("Denis", turns, [MAYA])
    labels.corrected([fix("T-1", "Maya")], turns, [MAYA])
    reply = extraction(facts=[labelled_fact("Maya likes tea.", speaker_id="Maya")])
    stamped_fact = labels.validated(IngestExtraction.model_validate(reply)).facts[0]
    assert stamped_fact.speaker_id == "PN-M"
