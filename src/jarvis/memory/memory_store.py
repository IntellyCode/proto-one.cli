from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import PresenceRollup, PresenceTransition, ProposalResolved
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.embedder import Embedder
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.pass_scope import PassScope
from jarvis.memory.pause_log import PauseLog
from jarvis.memory.person_store import PersonStore
from jarvis.memory.personality_store import PersonalityStore
from jarvis.memory.presence_store import PresenceStore
from jarvis.memory.proposal_store import ProposalStore
from jarvis.memory.retriever import Retriever
from jarvis.memory.revision_log import RevisionLog
from jarvis.memory.sdk_run_log import SdkRunLog
from jarvis.memory.task_message_log import TaskMessageLog
from jarvis.memory.task_store import TaskStore
from jarvis.memory.thought_repository import ThoughtStore
from jarvis.memory.turn_log import TurnLog
from jarvis.memory.voice_profile_store import VoiceProfileStore


class MemoryStore:
    """All persistent state of Jarvis in `<data_dir>/jarvis.db`, one attribute per store.

    `run()` persists the `PresenceTransition`, `PresenceRollup` and `ProposalResolved` events of
    the bus.
    """

    def __init__(self, config: JarvisConfig, bus: EventBus, embedder: Embedder) -> None:
        self._path = config.paths.data_dir / "jarvis.db"
        self._config_dir = config.paths.config_dir
        self._bus = bus
        self.database = Database()
        self.embedder = embedder
        self.turns = TurnLog(self.database, embedder)
        self.pauses = PauseLog(self.database)
        self.memories = MemoryRepository(self.database, embedder, config.memory)
        self.revisions = RevisionLog(self.database)
        self.persons = PersonStore(self.database)
        self.voices = VoiceProfileStore(self.database)
        self.retriever = Retriever(
            self.database, embedder, self.memories, self.persons, config.memory
        )
        self.kv = KvStore(self.database)
        self.presence = PresenceStore(self.database)
        self.tasks = TaskStore(self.database)
        self.task_messages = TaskMessageLog(self.database)
        self.runs = SdkRunLog(self.database, config.time.timezone)
        self.proposals = ProposalStore(self.database)
        self.heartbeats = HeartbeatLog(self.database)
        self.conversations = ConversationStore(self.database)
        self.lexicon = LexiconStore(self.database)
        self.personality = PersonalityStore(self.database)
        self.thoughts = ThoughtStore(self.database)

    async def open(self) -> None:
        """Creates the data directory, opens and migrates the database and seeds the owner.

        The pre-migration snapshot goes to `<data_dir>/backups/`, and a migrated database's owner
        takes the name the config directory's YAML files give it. The owner is person `owner`,
        stored without a name when absent.
        """
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        await self.database.open(self._path, self._path.parent / "backups", self._config_dir)
        await self.persons.seed_owner()

    @asynccontextmanager
    async def pass_scope(
        self,
        conversation_id: str | None,
        marker: Literal["ingested", "captured"] | None,
        kv: dict[str, str] | None = None,
    ) -> AsyncIterator[PassScope]:
        """Runs one maintenance pass as a single transaction.

        Every store call of the current task inside the block, through the yielded scope or any
        attribute of this store, joins the transaction and sees its earlier writes; each `apply`
        reads back its rows inside it. A clean exit stamps `ingested_ts` or `captured_ts` per
        `marker` when one is given, writes each `kv` pair, and commits the pass with them; an
        exception or cancellation rolls all of it back. Other tasks' store calls wait until the
        block ends.

        Args:
            conversation_id: The conversation the pass processes, or None for a pass over
                records from many conversations.
            marker: `ingested` for the sleep pass, `captured` for the lessons pass, or None.
            kv: The `kv` pairs the pass writes on its clean exit, such as its watermark.

        Yields:
            The scope that carries the pass's writes.
        """
        try:
            async with self.database.transaction():
                yield PassScope(
                    self.memories,
                    self.revisions,
                    self.heartbeats,
                    self.tasks,
                    self.kv,
                    self.lexicon,
                    self.personality,
                    self.turns,
                )
                if marker == "ingested":
                    await self.conversations.mark_ingested(conversation_id)
                if marker == "captured":
                    await self.conversations.mark_captured(conversation_id)
                for key, value in (kv or {}).items():
                    await self.kv.set(key, value)
        finally:
            self.turns.forget_cached()

    async def run(self) -> None:
        """Persists presence transitions, presence rollups and proposal resolutions."""
        subscription = self._bus.subscribe(PresenceTransition, PresenceRollup, ProposalResolved)
        async for event in subscription:
            match event:
                case PresenceTransition():
                    await self.presence.append_transition(event)
                case PresenceRollup():
                    await self.presence.append_rollup(event)
                case ProposalResolved():
                    await self.proposals.resolve(event)

    async def close(self) -> None:
        """Closes the database."""
        await self.database.close()
