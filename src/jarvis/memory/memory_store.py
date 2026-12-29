from jarvis.config import JarvisConfig
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.notice_store import NoticeStore
from jarvis.memory.sdk_run_log import SdkRunLog
from jarvis.memory.turn_log import TurnLog


class MemoryStore:
    """All persistent state of Jarvis in `<data_dir>/jarvis.db`, one attribute per store."""

    def __init__(self, config: JarvisConfig) -> None:
        self._path = config.paths.data_dir / "jarvis.db"
        self._config_dir = config.paths.config_dir
        self.database = Database()
        self.turns = TurnLog(self.database)
        self.kv = KvStore(self.database)
        self.runs = SdkRunLog(self.database)
        self.notices = NoticeStore(self.database)
        self.conversations = ConversationStore(self.database)
        self.exchanges = ExchangeLog(self.database)

    async def open(self) -> None:
        """Creates the data directory and opens the database, upgrading an older file.

        The pre-upgrade snapshot goes to `<data_dir>/backups/`.
        """
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        await self.database.open(self._path, self._path.parent / "backups", self._config_dir)

    async def close(self) -> None:
        """Closes the database."""
        await self.database.close()
