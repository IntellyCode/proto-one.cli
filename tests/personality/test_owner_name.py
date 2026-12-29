from jarvis.memory.kv_store import KvStore
from jarvis.personality.owner_name import OwnerName


async def test_an_unnamed_owner_is_the_owner(kv: KvStore):
    owner = OwnerName(kv)
    await owner.load()
    assert (owner.name, owner.label) == (None, "the owner")


async def test_learn_stores_the_name_and_a_restart_reads_it(kv: KvStore):
    await OwnerName(kv).learn("Alex")
    restarted = OwnerName(kv)
    await restarted.load()
    assert (restarted.name, restarted.label) == ("Alex", "Alex")
