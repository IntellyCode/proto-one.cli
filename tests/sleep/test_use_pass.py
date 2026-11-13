import pytest

from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.memory.scoring import next_stability
from jarvis.sleep.use_pass import USES_KEY, UsePass
from tests.memory.samples import add, turn
from tests.sleep.gist_samples import set_column

DAY_S = 86_400.0


@pytest.fixture(autouse=True)
async def conversation(store: MemoryStore):
    await store.conversations.open("C-1", 0.0)


def answered(turn_id: str, created_ts: float, ids: list[str]):
    return turn(
        turn_id,
        "C-1",
        created_ts,
        "answer",
        speaker="assistant",
        injected_ids=ids,
        created_ts=created_ts,
    )


async def seed(store: MemoryStore, *texts: str) -> list[str]:
    return await store.memories.apply(
        [add("fact", text) for text in texts], "sleep_agent", "S-1"
    )


async def test_the_first_run_marks_the_time_and_counts_nothing(store: MemoryStore):
    [memory_id] = await seed(store, "Denis drinks tea.")
    await store.turns.append(answered("T-1", 100.0, [memory_id]))
    await UsePass(store, now=lambda: 1_000.0).run()
    [memory] = await store.memories.get([memory_id])
    assert memory.access_count == 0
    assert await store.kv.get(USES_KEY) == "1000.0"


async def test_an_answered_turn_counts_one_use_of_each_injected_memory(store: MemoryStore):
    first, second = await seed(store, "Denis drinks tea.", "Denis works on Jarvis.")
    for memory_id in (first, second):
        await set_column(store, memory_id, last_accessed_ts=0.0)
    await store.kv.set(USES_KEY, "0")
    await store.turns.append(answered("T-1", 100.0, [first, first, second, "T-9", "R-1"]))
    await UsePass(store, now=lambda: 1_000.0).run()
    memories = await store.memories.get([first, second])
    assert [(m.access_count, m.last_accessed_ts) for m in memories] == [(1, 100.0), (1, 100.0)]
    assert await store.kv.get(USES_KEY) == "100.0"


async def test_a_core_memory_counts_no_use(store: MemoryStore):
    [memory_id] = await seed(store, "Denis drinks tea.")
    await store.memories.rank_core({memory_id: 1})
    [before] = await store.memories.get([memory_id])
    await store.kv.set(USES_KEY, "0")
    await store.turns.append(answered("T-1", 100.0, [memory_id]))
    await UsePass(store, now=lambda: 1_000.0).run()
    [memory] = await store.memories.get([memory_id])
    assert (memory.access_count, memory.last_accessed_ts) == (
        before.access_count,
        before.last_accessed_ts,
    )


async def test_an_archived_memory_counts_no_use(store: MemoryStore):
    [memory_id] = await seed(store, "Denis drinks tea.")
    await set_column(store, memory_id, status="archived")
    [before] = await store.memories.get([memory_id])
    await store.kv.set(USES_KEY, "0")
    await store.turns.append(answered("T-1", 100.0, [memory_id]))
    await UsePass(store, now=lambda: 1_000.0).run()
    [memory] = await store.memories.get([memory_id])
    assert (memory.access_count, memory.last_accessed_ts) == (
        before.access_count,
        before.last_accessed_ts,
    )


async def test_a_second_run_counts_only_newer_turns(store: MemoryStore):
    [memory_id] = await seed(store, "Denis drinks tea.")
    await set_column(store, memory_id, last_accessed_ts=0.0)
    await store.kv.set(USES_KEY, "0")
    await store.turns.append(answered("T-1", 100.0, [memory_id]))
    pass_ = UsePass(store, now=lambda: 1_000.0)
    await pass_.run()
    assert await store.kv.get(USES_KEY) == "100.0"
    await store.turns.append(answered("T-2", 200.0, [memory_id]))
    await pass_.run()
    [memory] = await store.memories.get([memory_id])
    assert memory.access_count == 2
    assert await store.kv.get(USES_KEY) == "200.0"


async def test_uses_across_turns_grow_stability_with_the_gap(
    store: MemoryStore, config: JarvisConfig
):
    [memory_id] = await seed(store, "Denis drinks tea.")
    base = 1_000_000.0
    await set_column(store, memory_id, last_accessed_ts=base)
    await store.kv.set(USES_KEY, str(base - 1.0))
    await store.turns.append(answered("T-1", base, [memory_id]))
    await store.turns.append(answered("T-2", base + 3 * DAY_S, [memory_id]))
    [before] = await store.memories.get([memory_id])
    guard = config.memory.stability_guard_days
    expected = next_stability(next_stability(before.strength, 0.0, guard), 3.0, guard)
    await UsePass(store, now=lambda: base).run()
    [memory] = await store.memories.get([memory_id])
    assert memory.strength == pytest.approx(expected)
    assert memory.access_count == 2
    assert memory.last_accessed_ts == base + 3 * DAY_S
