import shutil
import stat
from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore


@pytest.fixture
async def store(config: JarvisConfig, tmp_path: Path):
    config = config.model_copy(
        update={"paths": config.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    store = MemoryStore(config)
    await store.open()
    await store.conversations.open("C-1", 1_000.0)
    await store.conversations.close("C-1", 1_100.0, 4)
    yield store
    await store.close()


async def test_open_migrates_into_the_backups_directory_of_the_data_dir(
    config: JarvisConfig, tmp_path: Path, version_1_database: Path
):
    data = tmp_path / "data"
    data.mkdir()
    shutil.copy(version_1_database, data / "jarvis.db")
    config = config.model_copy(update={"paths": config.paths.model_copy(update={"data_dir": data})})
    store = MemoryStore(config)
    await store.open()
    await store.close()
    assert [entry.name.startswith("jarvis-v1-") for entry in (data / "backups").iterdir()] == [True]


async def test_a_new_data_directory_is_private(store: MemoryStore, tmp_path: Path):
    assert stat.S_IMODE((tmp_path / "data").stat().st_mode) == 0o700


async def test_open_seeds_an_unnamed_owner(store: MemoryStore):
    owner = await store.persons.get("owner")
    assert (owner.name, owner.guest_number) == (None, None)
    assert await store.persons.names("owner") == []
