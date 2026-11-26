import sqlite3

import pytest

from jarvis.contracts import Person
from jarvis.memory.database import Database
from jarvis.memory.person_store import PersonStore

VARGA = Person(person_id="P-L", name=None, guest_number=1, created_ts=10.0, last_spoken_ts=None)


@pytest.fixture
async def persons(database: Database) -> PersonStore:
    store = PersonStore(database)
    await store.seed_owner()
    await store.rename("owner", "Alex")
    return store


async def test_seed_owner_stores_an_unnamed_owner(database: Database):
    persons = PersonStore(database)
    await persons.seed_owner()
    owner = await persons.get("owner")
    assert (owner.person_id, owner.name, owner.guest_number) == ("owner", None, None)
    assert await persons.names("owner") == []


async def test_seed_owner_keeps_a_stored_owner_and_its_name(persons: PersonStore):
    await persons.seed_owner()
    owner = await persons.get("owner")
    assert (owner.person_id, owner.name, owner.guest_number) == ("owner", "Alex", None)
    assert [person.person_id for person in await persons.persons()] == ["owner"]


async def test_add_round_trips_a_permanent_guest(persons: PersonStore):
    await persons.add(VARGA)
    assert await persons.get("P-L") == VARGA
    assert await persons.next_guest_number() == 2
    with pytest.raises(sqlite3.IntegrityError):
        await persons.add(VARGA.model_copy(update={"person_id": "P-2"}))


async def test_names_hold_the_name_and_the_guest_label(persons: PersonStore):
    await persons.add(VARGA)
    assert await persons.names("P-L") == ["Guest 1"]
    await persons.rename("P-L", "Varga Moreau")
    assert await persons.names("P-L") == ["Varga Moreau", "Guest 1"]
    assert (await persons.get("P-L")).guest_number == 1
    assert await persons.names("P-404") == []


async def test_spoke_records_the_latest_speech(persons: PersonStore):
    await persons.add(VARGA)
    await persons.spoke("P-L", 99.0)
    assert (await persons.get("P-L")).last_spoken_ts == 99.0


async def test_delete_removes_the_person_and_its_names(persons: PersonStore):
    await persons.add(VARGA)
    await persons.delete("P-L")
    assert await persons.get("P-L") is None
    assert await persons.names("P-L") == []
