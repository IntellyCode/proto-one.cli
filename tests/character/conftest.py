import asyncio
import time
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.prompt_library import PromptLibrary
from tests.character.samples import Clock
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder

ROOT = Path(__file__).parents[2]


@pytest.fixture
def config(tmp_path: Path) -> JarvisConfig:
    config = JarvisConfig.load(ROOT / "config" / "jarvis.yaml")
    paths = config.paths.model_copy(update={"data_dir": tmp_path, "config_dir": ROOT / "config"})
    return config.model_copy(update={"paths": paths})


@pytest.fixture
async def bus() -> EventBus:
    return EventBus(asyncio.get_running_loop())


@pytest.fixture
async def store(config: JarvisConfig, bus: EventBus):
    store = MemoryStore(config, bus, FakeEmbedder())
    await store.open()
    yield store
    await store.close()


@pytest.fixture
def gateway() -> FakeClaudeGateway:
    return FakeClaudeGateway()


@pytest.fixture
def prompts(config: JarvisConfig) -> PromptLibrary:
    return PromptLibrary(
        config.paths.config_dir / "prompts", config.paths.data_dir / "run", config.owner.name
    )


@pytest.fixture
def core(config: JarvisConfig) -> CoreCharacter:
    return CoreCharacter(config.paths.config_dir / "personality" / "core.md")


@pytest.fixture
def clock() -> Clock:
    return Clock(time.time())
