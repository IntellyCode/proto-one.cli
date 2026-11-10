from jarvis.memory.database import Database
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.people.owner_name import OwnerName


async def test_an_unnamed_owner_reads_as_the_owner(database: Database):
    persons = PersonStore(database)
    await persons.seed_owner()
    owner = OwnerName(persons)
    await owner.load()
    assert (owner.name, owner.label) == (None, "the owner")


async def test_load_reads_the_stored_name(persons: PersonStore):
    owner = OwnerName(persons)
    await owner.load()
    assert (owner.name, owner.label) == ("Denis", "Denis")


async def test_learn_stores_the_name_and_a_restart_reads_it(database: Database):
    persons = PersonStore(database)
    await persons.seed_owner()
    owner = OwnerName(persons)
    await owner.load()
    await owner.learn("Denis")
    assert owner.label == "Denis"
    assert (await persons.get(OWNER)).name == "Denis"
    restarted = OwnerName(persons)
    await restarted.load()
    assert restarted.label == "Denis"


async def test_the_label_follows_a_rename(persons: PersonStore):
    owner = OwnerName(persons)
    await owner.load()
    await owner.learn("Denis Zenios")
    assert owner.label == "Denis Zenios"
    assert await persons.names(OWNER) == ["Denis Zenios"]
