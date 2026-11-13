from loguru import logger

from jarvis.memory import memory_index
from jarvis.memory.database import Database
from jarvis.memory.memory_index import MemoryIndex
from jarvis.memory.memory_repository import MemoryRepository
from tests.memory.samples import add


async def test_index_lists_topics_newest_first_outside_the_core(repository: MemoryRepository):
    batches = [
        add("stance", "Ambiguity explains the premium.", attrs={"topic": "Ellsberg paradox"}),
        add("fact", "Alex lives in Munich.", attrs={"subject": "home"}),
        add("episode", "We spoke about urns.", attrs={"topics": ["Ellsberg paradox", "urns"]}),
        add("fact", "Alex rents near the river.", attrs={"subject": "Home"}),
        add("fact", "Denis likes tea.", attrs={"subject": "tea"}),
        add("fact", "Denis's diagnosis.", attrs={"subject": "health"}, visibility="private"),
        add("reflection", "A quiet day.", attrs={}),
    ]
    ids = [
        (await repository.apply([op], "sleep_agent", f"S-{i}"))[0]
        for i, op in enumerate(batches)
    ]
    await repository.rank_core({ids[4]: 1})
    assert await MemoryIndex(repository).lines() == [
        "home | 2 facts",
        "Ellsberg paradox | 1 stance, 1 episode",
        "urns | 1 episode",
    ]


async def test_a_memory_flagged_with_an_empty_object_leaves_the_index(
    repository: MemoryRepository, database: Database
):
    [memory_id] = await repository.apply(
        [add("fact", "Denis's diagnosis.", attrs={"subject": "health"})], "sleep_agent", "S-1"
    )
    await database.run(
        lambda connection: connection.execute(
            "UPDATE memories SET attrs = json_set(attrs, '$.flagged', json('{}')) WHERE id = ?",
            (memory_id,),
        )
    )
    assert await MemoryIndex(repository).lines() == []


async def test_the_guard_keeps_the_newest_topics_within_its_characters(
    repository: MemoryRepository, monkeypatch
):
    batches = [
        add("stance", "Ambiguity explains the premium.", attrs={"topic": "Ellsberg paradox"}),
        add("fact", "Alex lives in Munich.", attrs={"subject": "home"}),
        add("episode", "We spoke about urns.", attrs={"topics": ["Ellsberg paradox", "urns"]}),
        add("fact", "Alex rents near the river.", attrs={"subject": "Home"}),
        add("fact", "Denis likes tea.", attrs={"subject": "tea"}),
    ]
    ids = [
        (await repository.apply([op], "sleep_agent", f"S-{i}"))[0]
        for i, op in enumerate(batches)
    ]
    await repository.rank_core({ids[4]: 1})
    monkeypatch.setattr(memory_index, "INDEX_GUARD_CHARS", 20)
    records = []
    sink = logger.add(records.append, level="INFO")
    assert await MemoryIndex(repository).lines() == ["home | 2 facts"]
    logger.remove(sink)
    assert any(
        "Memory index keeps 1 of 3 topics within 20 characters" in record for record in records
    )


async def test_an_index_inside_the_guard_logs_nothing(repository: MemoryRepository):
    batches = [
        add("stance", "Ambiguity explains the premium.", attrs={"topic": "Ellsberg paradox"}),
        add("fact", "Alex lives in Munich.", attrs={"subject": "home"}),
        add("episode", "We spoke about urns.", attrs={"topics": ["Ellsberg paradox", "urns"]}),
        add("fact", "Alex rents near the river.", attrs={"subject": "Home"}),
        add("fact", "Denis likes tea.", attrs={"subject": "tea"}),
    ]
    ids = [
        (await repository.apply([op], "sleep_agent", f"S-{i}"))[0]
        for i, op in enumerate(batches)
    ]
    await repository.rank_core({ids[4]: 1})
    records = []
    sink = logger.add(records.append, level="INFO")
    lines = await MemoryIndex(repository).lines()
    logger.remove(sink)
    assert lines == [
        "home | 2 facts",
        "Ellsberg paradox | 1 stance, 1 episode",
        "urns | 1 episode",
    ]
    assert not any("Memory index keeps" in record for record in records)
