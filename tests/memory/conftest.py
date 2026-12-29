from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.memory_config import MemoryConfig
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.time_sense import TimeSense
from tests.db_template import preopened
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.memory.samples import version_1, version_2


@pytest.fixture
def config(base_config: JarvisConfig) -> JarvisConfig:
    return base_config


@pytest.fixture
def memory_config(config: JarvisConfig) -> MemoryConfig:
    return config.memory


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
async def database(migrated_database: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "jarvis.db"
    database = Database()
    with preopened(migrated_database, path, monkeypatch):
        await database.open(path)
    yield database
    await database.close()


@pytest.fixture
async def conversations(database: Database) -> ConversationStore:
    store = ConversationStore(database)
    await store.open("C-1", 1_000.0)
    await store.open("C-2", 2_000.0)
    return store


@pytest.fixture
def time_sense(database: Database, conversations: ConversationStore) -> TimeSense:
    return TimeSense(TurnLog(database), conversations, None, owner())


@pytest.fixture(scope="session")
def version_1_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A version-1 database built once for the session, for tests to copy."""
    path = tmp_path_factory.mktemp("version_1") / "jarvis.db"
    version_1(path)
    return path


@pytest.fixture(scope="session")
def version_2_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A version-2 database built once for the session, for tests to copy."""
    path = tmp_path_factory.mktemp("version_2") / "jarvis.db"
    version_2(path)
    return path
