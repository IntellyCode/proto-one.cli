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
