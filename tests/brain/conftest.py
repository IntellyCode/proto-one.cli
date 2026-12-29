import asyncio
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.time_config import TimeConfig
from jarvis.intentions import Intentions
from jarvis.memory import MemoryStore
from jarvis.notes import Notes
from jarvis.personality import Personality
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.preset import preset_path
from jarvis.personality.prompt_library import PromptLibrary
from tests.db_template import preopened
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner

REPO_CONFIG = Path(__file__).parents[2] / "config"


@pytest.fixture
def config(base_config: JarvisConfig, tmp_path: Path) -> JarvisConfig:
    config_dir = tmp_path / "config"
    (config_dir / "prompts").mkdir(parents=True)
    (config_dir / "presets").mkdir()
    shutil.copy(REPO_CONFIG / "presets" / "jarvis.md", config_dir / "presets")
    for name in (
        "responder.md",
        "paradigm.md",
        "jarvis.md",
        "memory_shape.md",
        "decision_making.md",
    ):
        shutil.copy(REPO_CONFIG / "prompts" / name, config_dir / "prompts")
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
    store = MemoryStore(config)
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
    return PromptLibrary(paths.config_dir / "prompts", paths.data_dir / "run", owner(), "Jarvis")


@pytest.fixture
def character(config: JarvisConfig) -> CoreCharacter:
    return CoreCharacter(preset_path(config.paths.config_dir, "jarvis"), owner(), "Jarvis")


async def no_held() -> list[str]:
    """Returns no held intentions."""
    return []


def notes_of(config: JarvisConfig) -> Notes:
    """Returns the notes over the folders of `config`."""
    return Notes(
        config.paths.data_dir / "memory", config.owner_skills_dir, config.memory_file.max_chars
    )


async def told_none(keys: list[str]) -> set[str]:
    """Returns no told keys."""
    return set()


def intentions_of(memory: MemoryStore, parse=float) -> Intentions:
    """Returns the intentions over `memory`, their times in the machine's zone."""
    return Intentions(memory.database, [].append, parse, datetime.fromtimestamp, told_none)


@pytest.fixture
def brain_parts(config: JarvisConfig, memory: MemoryStore) -> dict:
    """The parts of the app that `Brain` takes."""
    return {"notes": notes_of(config), "intentions": intentions_of(memory)}


@pytest.fixture
def context(config: JarvisConfig, memory: MemoryStore, prompts: PromptLibrary) -> ContextAssembler:
    return ContextAssembler(
        Personality(config, memory, owner()),
        memory.turns,
        prompts,
        owner(),
        config,
        "",
        notes_of(config),
        no_held,
    )
