import time
from collections import Counter
from collections.abc import Callable

from loguru import logger

from jarvis.config.memory_config import MemoryConfig
from jarvis.contracts import Memory, MemoryKind
from jarvis.memory import scoring
from jarvis.memory.memory_repository import MemoryRepository

CORE_KINDS: list[MemoryKind] = ["preference", "lesson", "anticipation", "fact"]
CONDUCT, STYLE, PINNED, OPEN, FACT = range(5)


class CorePass:
    """Ranks the core memories, the tier the mind holds in every session prompt.

    The candidates are the active shared memories outside the flagged ones, in five groups:
    conduct rules, the `preference` and `lesson` memories at stage `principle` or explicit
    `candidate` about anything besides style; style rules, the same about `style`; pinned
    memories, every candidate carrying `attrs.pinned`; open threads, the `anticipation`
    memories, each a question left open for the owner; and facts whose retrievability is at
    least `core_min_retrievability`. Rules rank violated first, then by confidence, then newest
    first; pinned memories, open threads and facts rank by importance, then newest first.
    Memories enter in that order while their texts fit `core_budget_tokens` at 4 characters per
    token, and `rank_core` stores their ranks.
    """

    def __init__(
        self,
        memories: MemoryRepository,
        config: MemoryConfig,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._memories = memories
        self._budget_chars = 4 * config.core_budget_tokens
        self._min_r = config.core_min_retrievability
        self._now = now

    async def run(self) -> list[str]:
        """Ranks the core and returns its memory ids, rank 1 first."""
        now = self._now()
        candidates = []
        for memory in await self._memories.by_kind(CORE_KINDS):
            if memory.visibility != "shared" or memory.attrs.get("flagged"):
                continue
            in_use = _in_use(memory, now, self._min_r)
            if _group(memory, in_use) is not None:
                candidates.append((memory, in_use))
        ids = []
        chars = 0
        counts: Counter[int] = Counter()
        for memory, in_use in sorted(candidates, key=lambda pair: _order(*pair)):
            if chars + len(memory.text) + 1 > self._budget_chars:
                break
            chars += len(memory.text) + 1
            ids.append(memory.id)
            counts[_group(memory, in_use)] += 1
        await self._memories.rank_core({memory_id: rank for rank, memory_id in enumerate(ids, 1)})
        logger.info(
            "Core ranked {} memories in {} characters: {} rules, {} pinned, {} open, {} facts",
            len(ids),
            chars,
            counts[CONDUCT] + counts[STYLE],
            counts[PINNED],
            counts[OPEN],
            counts[FACT],
        )
        return ids


def _in_use(memory: Memory, now: float, min_r: float) -> bool:
    return (
        scoring.retrievability((now - memory.last_accessed_ts) / 86400, memory.strength)
        >= min_r
    )


def _group(memory: Memory, in_use: bool) -> int | None:
    if memory.attrs.get("pinned") is True:
        return PINNED
    if memory.kind == "anticipation":
        return OPEN
    if memory.kind == "fact":
        return FACT if in_use else None
    stage = memory.attrs["stage"]
    if stage == "principle" or (stage == "candidate" and memory.attrs["explicit"]):
        return STYLE if memory.attrs["about"] == "style" else CONDUCT
    return None


def _order(memory: Memory, in_use: bool) -> tuple[int, float, float, float]:
    group = _group(memory, in_use)
    if group in (CONDUCT, STYLE):
        violated = memory.attrs.get("times_violated", 0) == 0
        return (group, violated, -memory.confidence, -memory.created_ts)
    return (group, 0.0, -memory.importance, -memory.created_ts)
