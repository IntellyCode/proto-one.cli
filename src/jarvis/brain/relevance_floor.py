from loguru import logger

from jarvis.contracts import RecalledItem
from jarvis.memory.embedder import Embedder
from jarvis.memory.memory_repository import MemoryRepository

PAST_KINDS = frozenset({"episode", "fact"})


class RelevanceFloor:
    """Lets the past into a turn only by relevance.

    A recalled item is from the past when it is a turn of an earlier conversation, or an episode
    or fact none of whose source turns belongs to the current conversation; a stance is held to
    the same rule wherever it came from. Such an item stays only when the cosine the recall
    search produced is at least `min_cosine`; every other item stays. Each cosine is logged at
    DEBUG.
    """

    def __init__(self, embedder: Embedder, memories: MemoryRepository, min_cosine: float):
        self._embedder = embedder
        self._memories = memories
        self._min_cosine = min_cosine

    async def keep(self, items: list[RecalledItem], current: set[str]) -> list[RecalledItem]:
        """Returns the items of `items` that may enter a turn of the current conversation.

        Args:
            items: The recalled items, each carrying the cosine of its recall search.
            current: The turn ids of the current conversation.
        """
        sources = {
            memory.id: set(memory.source_turn_ids)
            for memory in await self._memories.get(
                [item.ref for item in items if item.source == "memory"]
            )
        }
        held = {
            (item.ref, item.source)
            for item in items
            if self._held(item, sources.get(item.ref, set()), current)
        }
        for item in items:
            if (item.ref, item.source) in held:
                logger.debug("Recall floor {}: cosine {:.3f}", item.ref, item.cosine)
        return [
            item
            for item in items
            if (item.ref, item.source) not in held or item.cosine >= self._min_cosine
        ]

    async def matching(self, texts: list[str], text: str) -> list[str]:
        """Returns the texts of `texts` at a cosine of at least `min_cosine` to `text`."""
        if not texts:
            return []
        query = await self._embedder.query(text)
        cosines = (await self._embedder.documents(texts)) @ query
        pairs = zip(texts, cosines, strict=True)
        return [item for item, cosine in pairs if cosine >= self._min_cosine]

    def _held(self, item: RecalledItem, sources: set[str], current: set[str]) -> bool:
        if item.source == "turn" or item.kind == "stance":
            return True
        return item.kind in PAST_KINDS and not sources & current
