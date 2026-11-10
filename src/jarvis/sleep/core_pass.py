from loguru import logger

from jarvis.config.memory_config import MemoryConfig
from jarvis.contracts import Memory, MemoryKind
from jarvis.memory.memory_repository import MemoryRepository

CORE_KINDS: list[MemoryKind] = ["preference", "lesson", "anticipation", "fact"]
CONDUCT, STYLE, OPEN, FACT = range(4)


class CorePass:
    """Ranks the core memories, the tier the mind holds in every session prompt.

    The candidates are the active shared memories outside the flagged ones, in this order of
    importance: conduct rules, the `preference` and `lesson` memories at stage `principle` or
    explicit `candidate` about anything besides style; style rules, the same about `style`;
    open threads, the `anticipation` memories, each a question left open for the owner; and
    facts. Rules rank violated first, then by confidence, then newest first; open threads and
    facts rank by importance, then newest first. Memories enter in that order while their
    texts fit `core_budget_tokens` at 4 characters per token, and `rank_core` stores their ranks.
    """

    def __init__(self, memories: MemoryRepository, config: MemoryConfig):
        self._memories = memories
        self._budget_chars = 4 * config.core_budget_tokens

    async def run(self) -> list[str]:
        """Ranks the core and returns its memory ids, rank 1 first."""
        candidates = [
            memory
            for memory in await self._memories.by_kind(CORE_KINDS)
            if memory.visibility == "shared"
            and not memory.attrs.get("flagged")
            and _group(memory) is not None
        ]
        ids = []
        chars = 0
        for memory in sorted(candidates, key=_order):
            if chars + len(memory.text) + 1 > self._budget_chars:
                break
            chars += len(memory.text) + 1
            ids.append(memory.id)
        await self._memories.rank_core({memory_id: rank for rank, memory_id in enumerate(ids, 1)})
        logger.info("Core ranked {} memories in {} characters", len(ids), chars)
        return ids


def _group(memory: Memory) -> int | None:
    if memory.kind == "anticipation":
        return OPEN
    if memory.kind == "fact":
        return FACT
    stage = memory.attrs["stage"]
    if stage == "principle" or (stage == "candidate" and memory.attrs["explicit"]):
        return STYLE if memory.attrs["about"] == "style" else CONDUCT
    return None


def _order(memory: Memory) -> tuple[int, float, float, float]:
    group = _group(memory)
    if group in (CONDUCT, STYLE):
        violated = memory.attrs.get("times_violated", 0) == 0
        return (group, violated, -memory.confidence, -memory.created_ts)
    return (group, 0.0, -memory.importance, -memory.created_ts)
