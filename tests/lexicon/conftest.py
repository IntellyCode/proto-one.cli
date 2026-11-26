import asyncio
import json
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.lexicon_config import LexiconConfig
from jarvis.lexicon.ordinary_words import VOCABULARY, OrdinaryWords
from jarvis.memory import MemoryStore
from tests.db_template import preopened
from tests.fakes.fake_embedder import FakeEmbedder

ROOT = Path(__file__).parents[2]
PIECES = ["<unk>", "▁the", "▁um", "▁uh", "▁Um", "▁zorblax", "quuxen"]


@pytest.fixture
def models_dir(tmp_path: Path) -> Path:
    path = tmp_path / "models" / VOCABULARY
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"joint": {"vocabulary": PIECES}}))
    return tmp_path / "models"


@pytest.fixture
def wiki_dir(tmp_path: Path) -> Path:
    path = tmp_path / "wiki"
    path.mkdir()
    return path


@pytest.fixture
def config(
    base_config: JarvisConfig, tmp_path: Path, models_dir: Path, wiki_dir: Path
) -> JarvisConfig:
    config = base_config
    paths = config.paths.model_copy(
        update={
            "data_dir": tmp_path / "data",
            "models_dir": models_dir,
            "config_dir": ROOT / "config",
            "wiki_dir": wiki_dir,
        }
    )
    return config.model_copy(update={"paths": paths})


@pytest.fixture
def lexicon_config(config: JarvisConfig) -> LexiconConfig:
    return config.lexicon


@pytest.fixture(scope="session")
def session_ordinary(tmp_path_factory: pytest.TempPathFactory) -> OrdinaryWords:
    models = tmp_path_factory.mktemp("models")
    (models / VOCABULARY).parent.mkdir(parents=True)
    (models / VOCABULARY).write_text(json.dumps({"joint": {"vocabulary": PIECES}}))
    return OrdinaryWords(models)


@pytest.fixture
def ordinary(session_ordinary: OrdinaryWords) -> OrdinaryWords:
    return session_ordinary


@pytest.fixture
async def bus() -> EventBus:
    return EventBus(asyncio.get_running_loop())


@pytest.fixture
async def store(
    config: JarvisConfig,
    bus: EventBus,
    migrated_database: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    store = MemoryStore(config, bus, FakeEmbedder())
    with preopened(migrated_database, config.paths.data_dir / "jarvis.db", monkeypatch):
        await store.open()
    yield store
    await store.close()
