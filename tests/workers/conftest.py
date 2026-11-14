from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.contracts import TaskRequest
from jarvis.memory.database import Database
from jarvis.memory.task_store import TaskStore
from jarvis.sdk.worker_policy import WorkerPolicy
from tests.db_template import preopened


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
def tasks(database: Database) -> TaskStore:
    return TaskStore(database)


@pytest.fixture
def policy(config: JarvisConfig, tmp_path: Path) -> WorkerPolicy:
    access = AccessConfig(deny_read=[])
    workers = config.workers.model_copy(update={"trusted_folders": []})
    paths = config.paths.model_copy(
        update={"data_dir": tmp_path / "data", "config_dir": tmp_path / "config"}
    )
    return WorkerPolicy(access, workers, paths, tmp_path)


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
