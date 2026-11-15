from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.memory.database import Database
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.personality_store import PersonalityStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.wiki import WikiReader
from tests.db_template import preopened
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner

DEFAULTS = Path(__file__).parents[2] / "config" / "jarvis.yaml"
PROMPTS = Path(__file__).parents[2] / "config" / "prompts"
SECTIONS = ["AmbiguityWiki", "PoliticalRiskWiki"]
PAGES = [
    "AmbiguityWiki/wiki/concepts/a.md",
    "AmbiguityWiki/wiki/concepts/b.md",
    "AmbiguityWiki/wiki/sources/c.md",
    "PoliticalRiskWiki/wiki/concepts/d.md",
    "PoliticalRiskWiki/wiki/sources/e.md",
    "PoliticalRiskWiki/wiki/sources/f.md",
]
OTHER_PAGES = [
    "AmbiguityWiki/Ambiguity Wiki.md",
    "AmbiguityWiki/CLAUDE.md",
    "AmbiguityWiki/wiki/categories.md",
    "AmbiguityWiki/wiki/log.md",
]


@pytest.fixture
def config(base_config: JarvisConfig) -> JarvisConfig:
    return base_config


@pytest.fixture
def heartbeat_config(config: JarvisConfig) -> HeartbeatConfig:
    """The default heartbeat configuration with an empty quiet-hours window."""
    return config.heartbeat.model_copy(update={"quiet_start": "00:00", "quiet_end": "00:00"})


@pytest.fixture
def wiki(tmp_path: Path) -> Path:
    """A wiki of six concept and source pages plus files the picker ignores."""
    root = tmp_path / "wiki"
    for page in [
        *PAGES,
        *OTHER_PAGES,
        "AmbiguityWiki/.tmp/hidden.md",
        "AmbiguityWiki/notes.txt",
        "OtherWiki/outside.md",
    ]:
        (root / page).parent.mkdir(parents=True, exist_ok=True)
        (root / page).write_text(f"# {page}\n")
    return root


@pytest.fixture
def reader(wiki: Path) -> WikiReader:
    return WikiReader(wiki, lambda: SECTIONS)


@pytest.fixture
def prompts(tmp_path: Path) -> PromptLibrary:
    return PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis")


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
def log(database: Database) -> HeartbeatLog:
    return HeartbeatLog(database)


@pytest.fixture
def kv(database: Database) -> KvStore:
    return KvStore(database)


@pytest.fixture
def memories(database: Database, config: JarvisConfig) -> MemoryRepository:
    return MemoryRepository(database, FakeEmbedder(), config.memory)


@pytest.fixture
def personality(database: Database) -> PersonalityStore:
    return PersonalityStore(database)
