from jarvis.contracts import Intention
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from tests.contracts.samples import INTENTION


def intention(intention_id: str, **fields) -> Intention:
    """Returns the sample intention with `intention_id` and `fields`."""
    return INTENTION.model_copy(update={"intention_id": intention_id, **fields})


async def test_due_returns_only_open_intentions_past_their_time(database: Database):
    store = IntentionStore(database)
    due = intention("I-1", due_ts=1_000.0)
    later = intention("I-2", due_ts=2_000.0)
    untimed = intention("I-3", due_ts=None)
    earlier = intention("I-4", due_ts=900.0)
    done = intention("I-5", due_ts=900.0, status="done")
    for record in (due, later, untimed, earlier, done):
        await store.add(record)
    assert await store.due(1_500.0) == [earlier, due]
    assert await store.close("I-1", "done", 1_600.0)
    assert not await store.close("I-1", "dropped", 1_700.0)
    assert {held.intention_id for held in await store.open()} == {"I-2", "I-3", "I-4"}
