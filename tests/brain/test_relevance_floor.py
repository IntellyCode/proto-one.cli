import numpy as np

from jarvis.brain.relevance_floor import RelevanceFloor
from jarvis.contracts import RecalledItem
from jarvis.memory import MemoryStore
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import add


class CountingEmbedder(FakeEmbedder):
    """`FakeEmbedder` that records every call."""

    def __init__(self):
        super().__init__()
        self.calls: list[tuple[str, object]] = []

    async def query(self, text: str) -> np.ndarray:
        """Records the query and returns its vector."""
        self.calls.append(("query", text))
        return await super().query(text)

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Records the documents and returns their vectors."""
        self.calls.append(("documents", tuple(texts)))
        return await super().documents(texts)


def item(ref: str, cosine: float, kind: str = "fact", source: str = "memory") -> RecalledItem:
    """Returns a recalled item of `kind` and `source` carrying `cosine`."""
    return RecalledItem(
        ref=ref,
        source=source,
        kind=kind,
        text="green tea",
        created_ts=0.0,
        confidence=0.7,
        score=0.0,
        cosine=cosine,
    )


async def test_an_item_exactly_at_the_floor_stays(memory: MemoryStore):
    floor = RelevanceFloor(CountingEmbedder(), memory.memories, 0.68)
    at = item("M-1", 0.68)
    assert await floor.keep([at], set()) == [at]


async def test_an_item_below_the_floor_is_dropped(memory: MemoryStore):
    floor = RelevanceFloor(CountingEmbedder(), memory.memories, 0.68)
    assert await floor.keep([item("M-1", 0.67)], set()) == []


async def test_no_embedding_call_is_made_for_recalled_items(memory: MemoryStore):
    embedder = CountingEmbedder()
    floor = RelevanceFloor(embedder, memory.memories, 0.68)
    items = [item("M-1", 0.9), item("T-1", 0.2, kind="turn", source="turn")]
    assert await floor.keep(items, set()) == [items[0]]
    assert embedder.calls == []


async def test_an_episode_of_this_conversation_stays_below_the_floor(memory: MemoryStore):
    [memory_id] = await memory.memories.apply(
        [add("episode", "We spoke about the weather.", source_turn_ids=["T-1"])],
        "sleep_agent",
        "S-1",
    )
    floor = RelevanceFloor(CountingEmbedder(), memory.memories, 0.68)
    here = item(memory_id, 0.1, kind="episode")
    assert await floor.keep([here], {"T-1"}) == [here]


async def test_a_stance_is_held_by_its_cosine(memory: MemoryStore):
    floor = RelevanceFloor(CountingEmbedder(), memory.memories, 0.68)
    assert await floor.keep([item("M-1", 0.4, kind="stance")], set()) == []


async def test_matching_embeds_the_raw_texts(memory: MemoryStore):
    embedder = CountingEmbedder()
    floor = RelevanceFloor(embedder, memory.memories, 0.0)
    assert await floor.matching(["green tea"], "green tea") == ["green tea"]
    assert [name for name, _ in embedder.calls] == ["query", "documents"]


async def test_empty_items_keep_nothing_and_embed_nothing(memory: MemoryStore):
    embedder = CountingEmbedder()
    floor = RelevanceFloor(embedder, memory.memories, 0.68)
    assert await floor.keep([], set()) == []
    assert embedder.calls == []
