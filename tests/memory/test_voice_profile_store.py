import sqlite3

import pytest

from jarvis.contracts import Person, VoiceProfile
from jarvis.memory.database import Database
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.person_store import PersonStore
from jarvis.memory.voice_profile_store import VoiceProfileStore
from tests.memory.samples import corrupt

PROFILE = VoiceProfile(
    person_id="P-L",
    centroid=[0.1, -0.25, 0.3333333333333333],
    embeddings=[[0.1, -0.2, 0.3], [0.1, -0.3, 0.36666666666666664]],
    n_updates=2,
    updated_ts=50.0,
)


@pytest.fixture
async def voices(database: Database) -> VoiceProfileStore:
    await PersonStore(database).add(
        Person(person_id="P-L", name="Varga", guest_number=1, created_ts=1.0, last_spoken_ts=None)
    )
    return VoiceProfileStore(database)


async def test_put_round_trips_and_replaces_a_profile(voices: VoiceProfileStore):
    await voices.put(PROFILE)
    assert await voices.get("P-L") == PROFILE
    updated = PROFILE.model_copy(update={"n_updates": 3, "updated_ts": 60.0})
    await voices.put(updated)
    assert await voices.profiles() == [updated]


async def test_put_of_a_profile_without_a_person_raises(voices: VoiceProfileStore):
    with pytest.raises(sqlite3.IntegrityError):
        await voices.put(PROFILE.model_copy(update={"person_id": "P-404"}))


@pytest.mark.parametrize(
    "assignment",
    ["centroid = '[0.0]'", "embeddings = '[]'", "n_updates = 0", "updated_ts = 0"],
)
async def test_put_rolls_back_a_column_changed_on_write(
    voices: VoiceProfileStore, database: Database, assignment: str
):
    await corrupt(database, "voice_profiles", "INSERT", assignment)
    with pytest.raises(LostWriteError) as error:
        await voices.put(PROFILE)
    assert (error.value.table, error.value.ids) == ("voice_profiles", ["P-L"])
    assert await voices.get("P-L") is None


async def test_delete_removes_the_profile(voices: VoiceProfileStore):
    await voices.put(PROFILE)
    await voices.delete("P-L")
    assert await voices.get("P-L") is None
    assert await voices.profiles() == []
