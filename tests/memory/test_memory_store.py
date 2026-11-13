import asyncio
import shutil
import stat
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import PresenceRollup, PresenceTransition, ProposalResolved
from jarvis.memory import MemoryStore
from tests.contracts.samples import (
    HEARTBEAT_RECORD,
    LEXICON_TERM,
    PRINCIPLE_REVISION,
    SPEECH_PROPOSAL,
    TRAIT,
    WORKER_TASK_RECORD,
)
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import add


@pytest.fixture
async def store(config: JarvisConfig, tmp_path: Path):
    config = config.model_copy(
        update={"paths": config.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    store = MemoryStore(config, EventBus(asyncio.get_running_loop()), FakeEmbedder())
    await store.open()
    await store.conversations.open("C-1", 1_000.0)
    await store.conversations.close("C-1", 1_100.0, 4)
    await store.heartbeats.append(HEARTBEAT_RECORD)
    yield store
    await store.close()


async def lessons_pass(store: MemoryStore, fail: bool):
    async with store.pass_scope("C-1", marker="captured") as scope:
        await scope.apply([add("lesson", "Denis said: be brief")], "lessons", "C-1")
        [rule_id] = await scope.apply([add("lesson", "Be brief.")], "lessons", "C-1")
        await scope.append_revision(
            PRINCIPLE_REVISION.model_copy(update={"principle_id": rule_id})
        )
        assert len(await store.memories.by_kind(["lesson"])) == 2
        if fail:
            raise RuntimeError("pass failed")


async def table_counts(store: MemoryStore) -> dict[str, int]:
    def counts(connection) -> dict[str, int]:
        tables = ["memories", "memory_vec", "memory_fts", "principle_revisions"]
        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in tables
        }

    return await store.database.run(counts)


EMPTY = {"memories": 0, "memory_vec": 0, "memory_fts": 0, "principle_revisions": 0}
ONE_PASS = {"memories": 2, "memory_vec": 2, "memory_fts": 2, "principle_revisions": 1}


async def test_pass_scope_commits_writes_and_marker_together(store: MemoryStore):
    await lessons_pass(store, fail=False)
    assert await table_counts(store) == ONE_PASS
    assert await store.conversations.pending_capture() == []
    assert [c.conversation_id for c in await store.conversations.pending_ingest()] == ["C-1"]


async def test_pass_scope_rolls_back_writes_and_marker_on_failure(store: MemoryStore):
    with pytest.raises(RuntimeError):
        await lessons_pass(store, fail=True)
    assert await table_counts(store) == EMPTY
    assert [c.conversation_id for c in await store.conversations.pending_capture()] == ["C-1"]


async def test_pass_scope_rolls_back_writes_and_marker_on_cancellation(store: MemoryStore):
    written = asyncio.Event()

    async def sleep_pass():
        async with store.pass_scope("C-1", marker="ingested") as scope:
            await scope.apply([add("episode", "a chat")], "sleep_agent", "C-1")
            await scope.mark_heartbeats_ingested([HEARTBEAT_RECORD.tick_id])
            written.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(sleep_pass())
    await written.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await table_counts(store) == EMPTY
    assert await store.heartbeats.uningested() == [HEARTBEAT_RECORD]
    assert [c.conversation_id for c in await store.conversations.pending_ingest()] == ["C-1"]


async def test_pass_retry_after_failure_yields_the_rows_of_one_pass(store: MemoryStore):
    with pytest.raises(RuntimeError):
        await lessons_pass(store, fail=True)
    await lessons_pass(store, fail=False)
    assert await table_counts(store) == ONE_PASS
    assert [memory.text for memory in await store.memories.by_kind(["lesson"])] == [
        "Denis said: be brief",
        "Be brief.",
    ]
    assert await store.conversations.pending_capture() == []


async def test_pass_scope_holds_other_tasks_until_it_ends(store: MemoryStore):
    entered = asyncio.Event()
    held = asyncio.Event()

    async def failing_pass():
        """Holds the scope until `held` is set, then raises."""
        async with store.pass_scope("C-1", marker="ingested") as scope:
            await scope.apply([add("episode", "a chat")], "sleep_agent", "C-1")
            entered.set()
            await held.wait()
            raise RuntimeError("pass failed")

    task = asyncio.create_task(failing_pass())
    await entered.wait()
    write = asyncio.create_task(store.kv.set("key", "value"))
    await asyncio.sleep(0)
    assert not write.done()
    held.set()
    with pytest.raises(RuntimeError):
        await task
    await write
    assert task.done()
    assert await store.kv.get("key") == "value"
    assert await table_counts(store) == EMPTY


WATERMARK = {"lexicon.through_ts": "1200.0", "sleep.last_long_ts": "1100.0"}


async def test_pass_scope_writes_kv_pairs_and_store_writes_on_a_clean_exit(store: MemoryStore):
    async with store.pass_scope(None, None, kv=WATERMARK) as scope:
        await scope.lexicon.upsert_term(LEXICON_TERM)
        await scope.personality.upsert_traits([TRAIT])
        await scope.kv_set("character.seed_sha256", "ab")
        await scope.mark_gists_ingested([HEARTBEAT_RECORD.tick_id])
    assert {key: await store.kv.get(key) for key in WATERMARK} == WATERMARK
    assert await store.kv.get("character.seed_sha256") == "ab"
    assert await store.lexicon.terms("owner", ["active"]) == [LEXICON_TERM]
    assert await store.personality.traits(["seed"]) == [TRAIT]
    assert await store.conversations.pending_ingest() != []
    assert await store.conversations.pending_capture() != []


async def test_pass_scope_rolls_back_kv_pairs_and_store_writes_on_a_raise(store: MemoryStore):
    await store.tasks.upsert(WORKER_TASK_RECORD)
    with pytest.raises(RuntimeError):
        async with store.pass_scope(None, None, kv=WATERMARK) as scope:
            await scope.lexicon.upsert_term(LEXICON_TERM)
            await scope.personality.upsert_traits([TRAIT])
            await scope.kv_set("character.seed_sha256", "ab")
            await scope.mark_task_gisted(WORKER_TASK_RECORD.task_id)
            raise RuntimeError("pass failed")
    assert [await store.kv.get(key) for key in [*WATERMARK, "character.seed_sha256"]] == [
        None,
        None,
        None,
    ]
    assert await store.lexicon.terms("owner", ["active"]) == []
    assert await store.personality.traits(["seed"]) == []
    assert await store.tasks.ungisted_done() == [WORKER_TASK_RECORD]


async def test_pass_scope_commits_its_kv_pairs_with_the_marker(store: MemoryStore):
    async with store.pass_scope("C-1", marker="ingested", kv=WATERMARK) as scope:
        await scope.mark_task_gisted("K-404")
    assert await store.conversations.pending_ingest() == []
    assert await store.kv.get("sleep.last_long_ts") == "1100.0"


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


async def test_run_persists_presence_and_proposal_events(config: JarvisConfig, tmp_path: Path):
    config = config.model_copy(
        update={"paths": config.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    bus = EventBus(asyncio.get_running_loop())
    store = MemoryStore(config, bus, FakeEmbedder())
    await store.open()
    await store.proposals.record(SPEECH_PROPOSAL, "accepted")
    runner = asyncio.create_task(store.run())
    await asyncio.sleep(0)
    rollup = PresenceRollup(
        ts=60.0,
        window_start=60.0,
        present_fraction=1.0,
        dominant_activity="reading",
        mean_valence=None,
        mean_arousal=None,
        n_frames_with_face=30,
    )
    bus.publish(
        PresenceTransition(
            ts=1.0, present=True, identity="owner", attention="agent", activity="sitting", conf=1.0
        )
    )
    bus.publish(rollup)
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
    transitions = await store.database.run(
        lambda connection: connection.execute("SELECT COUNT(*) FROM presence_log").fetchone()[0]
    )
    assert transitions == 1
    assert await store.presence.latest_rollup() == rollup
    assert await store.proposals.delivered_refs(0.0) == {SPEECH_PROPOSAL.source_ref}
    assert (tmp_path / "data" / "jarvis.db").exists()
    await store.close()
