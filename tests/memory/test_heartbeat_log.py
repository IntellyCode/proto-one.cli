from jarvis.memory.database import Database
from jarvis.memory.heartbeat_log import HeartbeatLog
from tests.contracts.samples import HEARTBEAT_RECORD, HEARTBEAT_RECORD_V2


async def test_last_read_uningested_and_mark_ingested(database: Database):
    log = HeartbeatLog(database)
    quiet = HEARTBEAT_RECORD.model_copy(
        update={"tick_id": "H-2", "ts": HEARTBEAT_RECORD.ts + 60.0, "outcome": "quiet"}
    )
    await log.append(HEARTBEAT_RECORD)
    await log.append(quiet)
    assert await log.last_read(HEARTBEAT_RECORD.page) == quiet.ts
    assert await log.last_read("AmbiguityWiki/other.md") is None
    assert await log.uningested() == [HEARTBEAT_RECORD]
    await log.mark_ingested([HEARTBEAT_RECORD.tick_id])
    assert await log.uningested() == []


async def test_since_returns_ticks_after(database: Database):
    log = HeartbeatLog(database)
    early = HEARTBEAT_RECORD.model_copy(update={"tick_id": "H-1", "ts": 1_000.0})
    late = HEARTBEAT_RECORD.model_copy(update={"tick_id": "H-2", "ts": 2_000.0})
    await log.append(early)
    await log.append(late)
    assert [record.tick_id for record in await log.since(1_500.0)] == ["H-2"]
    assert [record.tick_id for record in await log.since(1_000.0)] == ["H-1", "H-2"]


async def test_last_reads_returns_the_latest_tick_per_read_page(database: Database):
    log = HeartbeatLog(database)
    for tick_id, page, ts in (
        ("H-a-1", "a.md", 100.0),
        ("H-a-2", "a.md", 300.0),
        ("H-b-1", "b.md", 200.0),
    ):
        await log.append(
            HEARTBEAT_RECORD.model_copy(update={"tick_id": tick_id, "page": page, "ts": ts})
        )
    assert await log.last_reads(["a.md", "b.md", "c.md"]) == {"a.md": 300.0, "b.md": 200.0}


async def test_last_reads_of_no_pages_is_empty(database: Database):
    assert await HeartbeatLog(database).last_reads([]) == {}


async def test_pending_gists_and_mark_gists_ingested(database: Database):
    log = HeartbeatLog(database)
    done = HEARTBEAT_RECORD_V2.model_copy(update={"tick_id": "H-2", "ts": HEARTBEAT_RECORD.ts + 1})
    drafted = HEARTBEAT_RECORD_V2.model_copy(
        update={"tick_id": "H-3", "ts": HEARTBEAT_RECORD.ts + 2, "gist_ingested": False}
    )
    for record in (HEARTBEAT_RECORD, done, drafted):
        await log.append(record)
    assert await log.pending_gists() == [drafted]
    await log.mark_gists_ingested([drafted.tick_id])
    assert await log.pending_gists() == []
    ingested = drafted.model_copy(update={"gist_ingested": True})
    assert await log.uningested() == [HEARTBEAT_RECORD, done, ingested]
