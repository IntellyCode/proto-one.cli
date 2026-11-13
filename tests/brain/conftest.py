import asyncio
import shutil
from pathlib import Path

import pytest

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.time_config import TimeConfig
from jarvis.memory import MemoryStore
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary
from tests.brain.fakes import FakeTasks
from tests.db_template import preopened
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.owner import owner

REPO_CONFIG = Path(__file__).parents[2] / "config"


@pytest.fixture
def config(base_config: JarvisConfig, tmp_path: Path) -> JarvisConfig:
    config_dir = tmp_path / "config"
    (config_dir / "prompts").mkdir(parents=True)
    (config_dir / "personality").mkdir()
    shutil.copy(REPO_CONFIG / "personality" / "core.md", config_dir / "personality")
    for name in (
        "responder.md",
        "PARADIGM.md",
        "worker_answer.md",
        "worker_research.md",
        "worker_code.md",
        "worker_write.md",
    ):
        shutil.copy(REPO_CONFIG / "prompts" / name, config_dir / "prompts")
    (config_dir / "prompts" / "worker.md").write_text("Answer as JSON.\n")
    defaults = base_config
    paths = defaults.paths.model_copy(
        update={"data_dir": tmp_path / "data", "config_dir": config_dir}
    )
    return defaults.model_copy(
        update={"paths": paths, "time": TimeConfig(timezone="Europe/Berlin")}
    )


@pytest.fixture
async def bus() -> EventBus:
    return EventBus(asyncio.get_running_loop())


@pytest.fixture
async def memory(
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
def tasks() -> FakeTasks:
    return FakeTasks()


@pytest.fixture
def gateway() -> FakeClaudeGateway:
    return FakeClaudeGateway()


@pytest.fixture
def prompts(config: JarvisConfig) -> PromptLibrary:
    paths = config.paths
    return PromptLibrary(paths.config_dir / "prompts", paths.data_dir / "run", owner())


@pytest.fixture
def context(
    config: JarvisConfig, memory: MemoryStore, tasks: FakeTasks, prompts: PromptLibrary
) -> ContextAssembler:
    return ContextAssembler(
        Personality(config, memory, owner()),
        memory.retriever,
        memory.embedder,
        memory.memories,
        memory.turns,
        tasks,
        memory.tasks,
        None,
        memory.proposals,
        None,
        prompts,
        memory.persons,
        owner(),
        config,
        present=dict,
    )
