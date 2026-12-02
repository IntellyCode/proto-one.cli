from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import ProposalResolved
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.embedder import Embedder
from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.pause_log import PauseLog
from jarvis.memory.person_store import PersonStore
from jarvis.memory.proposal_store import ProposalStore
from jarvis.memory.sdk_run_log import SdkRunLog
from jarvis.memory.turn_log import TurnLog


class MemoryStore:
    """All persistent state of Jarvis in `<data_dir>/jarvis.db`, one attribute per store.

    `persons` holds the owner's row, which carries his name, and `lexicon` the lexicon's terms.
    `run()` persists the
    `ProposalResolved` events of the bus.
    """

    def __init__(self, config: JarvisConfig, bus: EventBus, embedder: Embedder) -> None:
        self._path = config.paths.data_dir / "jarvis.db"
        self._config_dir = config.paths.config_dir
        self._bus = bus
        self.database = Database()
        self.embedder = embedder
        self.turns = TurnLog(self.database, embedder)
        self.pauses = PauseLog(self.database)
        self.persons = PersonStore(self.database)
        self.kv = KvStore(self.database)
        self.runs = SdkRunLog(self.database, config.time.timezone)
        self.proposals = ProposalStore(self.database)
        self.conversations = ConversationStore(self.database)
        self.lexicon = LexiconStore(self.database)
        self.exchanges = ExchangeLog(self.database)

    async def open(self) -> None:
        """Creates the data directory, opens and migrates the database and seeds the owner.

        The pre-migration snapshot goes to `<data_dir>/backups/`, and a migrated database's owner
        takes the name the config directory's YAML files give it. The owner is person `owner`,
        stored without a name when absent.
        """
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        await self.database.open(self._path, self._path.parent / "backups", self._config_dir)
        await self.persons.seed_owner()

    async def run(self) -> None:
        """Persists proposal resolutions."""
        subscription = self._bus.subscribe(ProposalResolved)
        async for event in subscription:
            await self.proposals.resolve(event)

    async def close(self) -> None:
        """Closes the database."""
        await self.database.close()
