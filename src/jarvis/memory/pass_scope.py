import numpy as np

from jarvis.contracts import MemoryAuthor, MemoryOp, PrincipleRevision
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.personality_store import PersonalityStore
from jarvis.memory.revision_log import RevisionLog
from jarvis.memory.task_store import TaskStore
from jarvis.memory.turn_log import TurnLog


class PassScope:
    """The writes of one maintenance pass, all inside the transaction of `pass_scope`.

    `lexicon` and `personality` are the lexicon and character stores, joined to the same
    transaction.
    """

    def __init__(
        self,
        memories: MemoryRepository,
        revisions: RevisionLog,
        heartbeats: HeartbeatLog,
        tasks: TaskStore,
        kv: KvStore,
        lexicon: LexiconStore,
        personality: PersonalityStore,
        turns: TurnLog,
    ) -> None:
        self._memories = memories
        self._revisions = revisions
        self._heartbeats = heartbeats
        self._tasks = tasks
        self._kv = kv
        self.lexicon = lexicon
        self.personality = personality
        self._turns = turns

    async def apply(
        self,
        ops: list[MemoryOp],
        author: MemoryAuthor,
        run_id: str,
        vectors: np.ndarray | None = None,
    ) -> list[str]:
        """Applies `ops` as `MemoryRepository.apply` does and returns one id per op."""
        return await self._memories.apply(ops, author, run_id, vectors)

    async def use(self, uses: list[tuple[str, float]]) -> None:
        """Counts memory uses as `MemoryRepository.use` does."""
        await self._memories.use(uses)

    async def append_revision(self, revision: PrincipleRevision) -> None:
        """Stores `revision` in the principle history."""
        await self._revisions.append(revision)

    async def mark_heartbeats_ingested(self, ids: list[str]) -> None:
        """Marks the heartbeat ticks with `ids` as ingested into long-term memory."""
        await self._heartbeats.mark_ingested(ids)

    async def mark_gists_ingested(self, tick_ids: list[str]) -> None:
        """Marks the gist drafts of the heartbeat ticks with `tick_ids` as ingested."""
        await self._heartbeats.mark_gists_ingested(tick_ids)

    async def mark_task_gisted(self, task_id: str) -> None:
        """Stamps the worker task with `task_id` as gisted."""
        await self._tasks.mark_gisted(task_id)

    async def kv_set(self, key: str, value: str) -> None:
        """Stores `value` under `key` in the `kv` table."""
        await self._kv.set(key, value)

    async def correct_speakers(self, persons: dict[str, str]) -> int:
        """Sets the person of each user turn in `persons`, inside the pass's transaction."""
        return await self._turns.correct_persons(persons)
