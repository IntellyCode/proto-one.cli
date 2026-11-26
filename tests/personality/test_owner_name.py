from jarvis.memory.database import Database
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.personality.owner_name import OwnerName


async def test_load_reads_the_stored_name(persons: PersonStore):
    owner = OwnerName(persons)
    await owner.load()
    assert (owner.name, owner.label) == ("Alex", "Alex")


async def test_learn_stores_the_name_and_a_restart_reads_it(database: Database):
    persons = PersonStore(database)
    await persons.seed_owner()
    owner = OwnerName(persons)
    await owner.load()
    await owner.learn("Alex")
    assert owner.label == "Alex"
    assert (await persons.get(OWNER)).name == "Alex"
    restarted = OwnerName(persons)
    await restarted.load()
    assert restarted.label == "Alex"
