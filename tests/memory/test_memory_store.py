import asyncio
import shutil
import stat
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import ProposalResolved
from jarvis.memory import MemoryStore
from tests.contracts.samples import SPEECH_PROPOSAL
from tests.fakes.fake_embedder import FakeEmbedder


@pytest.fixture
async def store(config: JarvisConfig, tmp_path: Path):
    config = config.model_copy(
        update={"paths": config.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    store = MemoryStore(config, EventBus(asyncio.get_running_loop()), FakeEmbedder())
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
    store = MemoryStore(config, EventBus(asyncio.get_running_loop()), FakeEmbedder())
    await store.open()
    await store.close()
    assert [entry.name.startswith("jarvis-v1-") for entry in (data / "backups").iterdir()] == [True]


async def test_a_new_data_directory_is_private(store: MemoryStore, tmp_path: Path):
    assert stat.S_IMODE((tmp_path / "data").stat().st_mode) == 0o700


async def test_open_seeds_an_unnamed_owner(store: MemoryStore):
    owner = await store.persons.get("owner")
    assert (owner.name, owner.guest_number) == (None, None)
    assert await store.persons.names("owner") == []


async def test_run_persists_proposal_resolutions(config: JarvisConfig, tmp_path: Path):
    config = config.model_copy(
        update={"paths": config.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    bus = EventBus(asyncio.get_running_loop())
    store = MemoryStore(config, bus, FakeEmbedder())
    await store.open()
    await store.proposals.record(SPEECH_PROPOSAL, "accepted")
    runner = asyncio.create_task(store.run())
    await asyncio.sleep(0)
    bus.publish(
        ProposalResolved(
            ts=2.0,
            proposal_id=SPEECH_PROPOSAL.proposal_id,
            source_ref=SPEECH_PROPOSAL.source_ref,
            outcome="delivered",
        )
    )
    for _ in range(100):
        if await store.proposals.delivered_refs(0.0):
            break
        await asyncio.sleep(0.01)
    runner.cancel()
    assert await store.proposals.delivered_refs(0.0) == {SPEECH_PROPOSAL.source_ref}
    assert (tmp_path / "data" / "jarvis.db").exists()
    await store.close()
