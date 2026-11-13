import sqlite3

import pytest

from jarvis.contracts import Person, SpeakerCorrection
from jarvis.memory.database import Database
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.person_store import PersonStore
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from tests.memory.samples import corrupt

CORRECTION = SpeakerCorrection(
    segment_id="SG-1",
    start_ts=10.0,
    end_ts=12.5,
    attributed_id="owner",
    corrected_id="P-A",
    turn_id="T-3",
    ts=20.0,
    score=0.91,
    embedding=[0.6, -0.8, 0.0],
    applied_ts=None,
)


@pytest.fixture
async def persons(database: Database) -> PersonStore:
    persons = PersonStore(database)
    await persons.seed_owner()
    await persons.rename("owner", "Denis")
    await persons.add(
        Person(person_id="P-A", name="Angela", guest_number=1, created_ts=1.0, last_spoken_ts=None)
    )
    return persons


@pytest.fixture
def corrections(database: Database, persons: PersonStore) -> SpeakerCorrectionStore:
    return SpeakerCorrectionStore(database)


async def test_add_round_trips_and_replaces_the_correction_of_a_segment(
    corrections: SpeakerCorrectionStore,
):
    await corrections.add([CORRECTION])
    assert await corrections.pending() == [CORRECTION]
    later = CORRECTION.model_copy(update={"ts": 30.0, "score": None, "attributed_id": None})
    await corrections.add([later])
    assert await corrections.corrections() == [later]


async def test_applied_corrections_leave_the_pending_list(corrections: SpeakerCorrectionStore):
    other = CORRECTION.model_copy(update={"segment_id": "SG-2", "ts": 21.0})
    await corrections.add([CORRECTION, other])
    await corrections.applied([CORRECTION], 40.0)
    assert await corrections.pending() == [other]
    assert (await corrections.corrections())[0].applied_ts == 40.0


async def test_a_correction_to_an_absent_person_raises(corrections: SpeakerCorrectionStore):
    with pytest.raises(sqlite3.IntegrityError):
        await corrections.add([CORRECTION.model_copy(update={"corrected_id": "P-404"})])


async def test_forgetting_a_person_removes_their_corrections(
    corrections: SpeakerCorrectionStore, persons: PersonStore
):
    await corrections.add([CORRECTION])
    await persons.delete("P-A")
    assert await corrections.corrections() == []


async def test_add_rolls_back_a_column_changed_on_write(
    corrections: SpeakerCorrectionStore, database: Database
):
    await corrupt(database, "speaker_corrections", "INSERT", "embedding = '[]'")
    with pytest.raises(LostWriteError) as error:
        await corrections.add([CORRECTION])
    assert (error.value.table, error.value.ids) == ("speaker_corrections", ["SG-1"])
    assert await corrections.corrections() == []
