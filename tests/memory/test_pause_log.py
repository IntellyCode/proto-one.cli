from jarvis.memory.database import Database
from jarvis.memory.pause_log import PauseLog
from tests.contracts.samples import PAUSE_RECORD, PAUSE_RECORD_V2


async def test_append_and_mark_resumed(database: Database):
    log = PauseLog(database)
    await log.append(PAUSE_RECORD)
    await log.mark_resumed(PAUSE_RECORD.pause_id)
    row = await database.run(
        lambda connection: connection.execute(
            "SELECT outcome, ticks FROM pauses WHERE pause_id = ?", (PAUSE_RECORD.pause_id,)
        ).fetchone()
    )
    assert row["outcome"] == "committed_then_resumed"
    assert row["ticks"].startswith("[")


async def test_all_returns_every_pause_with_its_mode_fields(database: Database):
    log = PauseLog(database)
    patient = PAUSE_RECORD_V2.model_copy(
        update={"pause_id": "P-2", "started_ts": PAUSE_RECORD.started_ts + 10.0}
    )
    await log.append(patient)
    await log.append(PAUSE_RECORD)
    assert await log.all() == [PAUSE_RECORD, patient]
    assert await log.all(mode="patient") == [patient]
    assert await log.all(mode="normal") == [PAUSE_RECORD]
