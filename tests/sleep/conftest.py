import asyncio
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sleep.gist_verifier import GistVerifier
from jarvis.sleep.gist_writer import GistWriter
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.wiki import WikiReader
from tests.db_template import preopened
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner
from tests.sleep.gist_samples import WIKI_PAGES

ROOT = Path(__file__).parents[2]


@pytest.fixture
def config(base_config: JarvisConfig, tmp_path: Path) -> JarvisConfig:
    config = base_config
    paths = config.paths.model_copy(update={"data_dir": tmp_path, "config_dir": ROOT / "config"})
    return config.model_copy(update={"paths": paths})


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


@pytest.fixture
def gateway() -> FakeClaudeGateway:
    return FakeClaudeGateway()


@pytest.fixture
def wiki(tmp_path: Path) -> Path:
    """A wiki section of two concept pages, three source pages and a log page."""
    root = tmp_path / "wiki"
    for path, text in WIKI_PAGES.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return root


@pytest.fixture
def reader(wiki: Path) -> WikiReader:
    return WikiReader(wiki, lambda: ["AmbiguityWiki"])


@pytest.fixture
def prompts(config: JarvisConfig) -> PromptLibrary:
    return PromptLibrary(
        ROOT / "config" / "prompts", config.paths.data_dir / "run", owner(), "Jarvis"
    )


@pytest.fixture
def writer(
    gateway: FakeClaudeGateway, prompts: PromptLibrary, config: JarvisConfig
) -> GistWriter:
    return GistWriter(gateway, prompts, config.sleep.gist_budget_usd)


@pytest.fixture
def verifier(
    gateway: FakeClaudeGateway, prompts: PromptLibrary, writer: GistWriter, config: JarvisConfig
) -> GistVerifier:
    return GistVerifier(SentenceCheck(gateway, prompts, config.sleep.check_budget_usd), writer)
