from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.config import JarvisConfig
from jarvis.contracts import TaskRequest
from jarvis.memory.database import Database
from jarvis.memory.task_store import TaskStore

DEFAULTS = Path(__file__).parents[2] / "config" / "jarvis.yaml"


@pytest.fixture
def config() -> JarvisConfig:
    return JarvisConfig.load(DEFAULTS)


@pytest.fixture
async def database(tmp_path: Path):
    database = Database()
    await database.open(tmp_path / "jarvis.db")
    yield database
    await database.close()


@pytest.fixture
def tasks(database: Database) -> TaskStore:
    return TaskStore(database)


@pytest.fixture
def context(tmp_path: Path):
    """A `TaskContext`-shaped callable that echoes the question as the prompt."""
    prompt = tmp_path / "worker.md"
    prompt.write_text("Worker prompt.")

    async def for_task(request: TaskRequest) -> SimpleNamespace:
        return SimpleNamespace(
            system_prompt_path=prompt,
            prompt=f"Question: {request.question}",
            injected_ids=["M-1"],
        )

    return for_task
