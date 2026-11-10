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
