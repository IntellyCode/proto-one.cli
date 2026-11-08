from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.memory_config import MemoryConfig
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.memory_repository import MemoryRepository
from tests.db_template import preopened
from tests.fakes.fake_embedder import FakeEmbedder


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
async def database(
    migrated_database: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path = tmp_path / "jarvis.db"
    database = Database()
    with preopened(migrated_database, path, monkeypatch):
        await database.open(path)
    yield database
    await database.close()


@pytest.fixture
def repository(
    database: Database, embedder: FakeEmbedder, memory_config: MemoryConfig
) -> MemoryRepository:
    return MemoryRepository(database, embedder, memory_config)


@pytest.fixture
async def conversations(database: Database) -> ConversationStore:
    store = ConversationStore(database)
    await store.open("C-1", 1_000.0)
    await store.open("C-2", 2_000.0)
    return store
