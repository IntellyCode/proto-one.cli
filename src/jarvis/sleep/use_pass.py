import time
from collections.abc import Callable

from loguru import logger

from jarvis.memory import MemoryStore

USES_KEY = "memory.uses_through_ts"


class UsePass:
    """Counts the uses of memories from the turns Jarvis answered aloud.

    Each assistant turn created after `kv[USES_KEY]` that carries injected ids counts one use,
    at the turn's `created_ts`, of each injected memory that is active and holds no
    `core_rank`; the session prompt's core memories ride on every turn and count none. The uses
    and the new `kv[USES_KEY]`, the newest turn's `created_ts`, commit in one `pass_scope`. With
    no `kv[USES_KEY]`, the first run stores the current time and counts nothing.

    Args:
        store: The memory store.
        now: The clock.
    """

    def __init__(self, store: MemoryStore, now: Callable[[], float] = time.time) -> None:
        self._store = store
        self._now = now

    async def run(self) -> None:
        """Counts the uses since the last run."""
        mark = await self._store.kv.get(USES_KEY)
        if mark is None:
            now = self._now()
            async with self._store.pass_scope(None, None, kv={USES_KEY: str(now)}):
                pass
            logger.info("Use pass starts counting at {:.0f}", now)
            return
        turns = await self._store.turns.answered_since(float(mark))
        if not turns:
            return
        ids = list(dict.fromkeys(memory_id for turn in turns for memory_id in turn.injected_ids))
        memories = await self._store.memories.get(ids)
        counted = {
            memory.id
            for memory in memories
            if memory.status == "active" and memory.core_rank is None
        }
        uses = [
            (memory_id, turn.created_ts)
            for turn in turns
            for memory_id in dict.fromkeys(turn.injected_ids)
            if memory_id in counted
        ]
        async with self._store.pass_scope(
            None, None, kv={USES_KEY: str(turns[-1].created_ts)}
        ) as scope:
            await scope.use(uses)
        logger.info("Use pass counted {} uses over {} turns", len(uses), len(turns))
