import asyncio
import time
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.memory import MemoryStore
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.prompt_library import PromptLibrary
from tests.character.samples import Clock
from tests.db_template import preopened
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner

ROOT = Path(__file__).parents[2]
MEASUREMENT_PAGE = "AmbiguityWiki/wiki/sources/measurement-index.md"
SURVEY_PAGE = "AmbiguityWiki/wiki/sources/measurement-survey.md"
AVERSION_PAGE = "AmbiguityWiki/wiki/sources/aversion-lab.md"
UNCATEGORISED_PAGE = "AmbiguityWiki/wiki/concepts/uncategorised.md"
NEW_PAGE = "AmbiguityWiki/wiki/sources/new-category.md"
WIKI = {
    "AmbiguityWiki/wiki/categories.md": (
        "---\ntype: meta\ncategories:\n"
        '  - name: "Books and Reviews"\n'
        '  - name: "Measurement"\n'
        '  - name: "Ambiguity Aversion"\n'
        "---\n\n"
        "**Books and Reviews** — survey and book-length synthesis.\n"
        "**Measurement** — constructing an index of ambiguity.\n"
        "**Ambiguity Aversion** — experimental evidence on aversion.\n"
    ),
    MEASUREMENT_PAGE: (
        '---\ntitle: "Index Construction"\ncategory: "Measurement"\n---\n\n'
        "# Index Construction\n\nAn index of ambiguity.\n"
    ),
    SURVEY_PAGE: (
        '---\ntitle: "A Survey of Measures"\ncategory: "Books and Reviews"\n---\n\n'
        "# A Survey of Measures\n"
    ),
    AVERSION_PAGE: (
        '---\ntitle: "Lab Aversion"\ncategory: "Ambiguity Aversion"\n---\n\n'
        "# Lab Aversion\n"
    ),
    UNCATEGORISED_PAGE: (
        '---\ntitle: "Uncategorised"\n---\n\n# Uncategorised\n\n' + "measurement " * 40 + "\n"
    ),
    NEW_PAGE: '---\ntitle: "New"\ncategory: "Brand New"\n---\n\n# New\n',
}


@pytest.fixture
def wiki(tmp_path: Path) -> Path:
    """A wiki with a category taxonomy, declared categories and one page without one."""
    root = tmp_path / "wiki"
    for page, text in WIKI.items():
        (root / page).parent.mkdir(parents=True, exist_ok=True)
        (root / page).write_text(text)
    return root


@pytest.fixture
def config(base_config: JarvisConfig, tmp_path: Path, wiki: Path) -> JarvisConfig:
    config = base_config
    paths = config.paths.model_copy(
        update={"data_dir": tmp_path, "config_dir": ROOT / "config", "wiki_dir": wiki}
    )
    return config.model_copy(update={"paths": paths})


@pytest.fixture
def topics(config: JarvisConfig) -> WikiTopics:
    return WikiTopics(
        config.paths.wiki_dir,
        config.paths.wiki_sections,
        FakeEmbedder(),
        config.character.accumulation["cluster_cosine"],
    )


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
def prompts(config: JarvisConfig) -> PromptLibrary:
    paths = config.paths
    return PromptLibrary(paths.config_dir / "prompts", paths.data_dir / "run", owner())


@pytest.fixture
def core(config: JarvisConfig) -> CoreCharacter:
    return CoreCharacter(config.paths.config_dir / "personality" / "core.md")


@pytest.fixture
def clock() -> Clock:
    return Clock(time.time())
