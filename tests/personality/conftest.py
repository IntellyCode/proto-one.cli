from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.time_sense import TimeSense
from tests.db_template import preopened
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner


@pytest.fixture
def config(base_config: JarvisConfig) -> JarvisConfig:
    return base_config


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
def turns(database: Database) -> TurnLog:
    return TurnLog(database, FakeEmbedder())


@pytest.fixture
def conversations(database: Database) -> ConversationStore:
    return ConversationStore(database)


@pytest.fixture
def heartbeats(database: Database) -> HeartbeatLog:
    return HeartbeatLog(database)


@pytest.fixture
def repository(database: Database, config: JarvisConfig) -> MemoryRepository:
    return MemoryRepository(database, FakeEmbedder(), config.memory)


@pytest.fixture
def time_sense(
    turns: TurnLog, conversations: ConversationStore, heartbeats: HeartbeatLog
) -> TimeSense:
    return TimeSense(turns, conversations, heartbeats, "Europe/Berlin", owner())
