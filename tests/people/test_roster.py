import numpy as np

from jarvis.contracts import Person, SpeakerLabel
from jarvis.people.roster import Roster

DENIS = Person(
    person_id="owner", name="Denis", guest_number=None, created_ts=1.0, last_spoken_ts=None
)
GUEST = Person(person_id="PN-1", name=None, guest_number=1, created_ts=2.0, last_spoken_ts=None)
VECTOR = np.array([1.0, 0.0], dtype=np.float32)


def label(segment_id: str, person: Person, display: str) -> SpeakerLabel:
    return SpeakerLabel(
        segment_id=segment_id,
        start_ts=1.0,
        end_ts=2.0,
        person_id=person.person_id,
        display=display,
        band="known",
        score=0.9,
    )


def test_record_tracks_presence_labels_and_speaker_changes():
    roster = Roster()
    roster.record("U-1", label("SG-1", DENIS, "Denis"), DENIS, VECTOR)
    assert roster.change is None
    roster.record("U-1", label("SG-2", GUEST, "Guest 1"), GUEST, None)
    assert roster.change == ("Denis", "Guest 1")
    roster.record("U-2", label("SG-3", GUEST, "Guest 1"), GUEST, None)
    assert roster.change is None
    assert roster.present == [DENIS, GUEST]
    assert [lb.segment_id for lb in roster.labels("U-1")] == ["SG-1", "SG-2"]
    assert roster.last.segment_id == "SG-3"
    assert roster.labels("U-9") == []
    assert roster.vector("SG-1") is VECTOR
    assert roster.vector("SG-2") is None


def test_state_and_restore_round_trip():
    roster = Roster()
    first = label("SG-1", DENIS, "Denis")
    second = label("SG-2", GUEST, "Guest 1")
    roster.record("U-1", first, DENIS, VECTOR)
    roster.record("U-1", second, GUEST, None)
    labels, vectors, last = roster.state()
    restored = Roster()
    restored.restore([DENIS, GUEST], labels, vectors, last)
    assert restored.labels("U-1") == [first, second]
    assert np.array_equal(restored.vector("SG-1"), VECTOR)
    assert restored.vector("SG-2") is None
    assert restored.last == second
    assert restored.present == [DENIS, GUEST]


def test_update_renames_a_present_person_and_clear_forgets_the_conversation():
    roster = Roster()
    roster.record("U-1", label("SG-1", GUEST, "Guest 1"), GUEST, VECTOR)
    named = GUEST.model_copy(update={"name": "Varga"})
    roster.update(named)
    roster.update(DENIS)
    assert roster.present == [named]
    roster.clear()
    assert (roster.present, roster.labels("U-1"), roster.last) == ([], [], None)
    assert roster.vector("SG-1") is None
