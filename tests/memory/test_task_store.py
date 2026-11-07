from jarvis.contracts import WorkerTaskRecord
from jarvis.memory.database import Database
from jarvis.memory.task_store import TaskStore
from tests.contracts.samples import WORKER_TASK_RECORD, WORKER_TASK_RECORD_V2


async def test_upsert_replaces_and_running_lists_unfinished_tasks(database: Database):
    store = TaskStore(database)
    queued = WORKER_TASK_RECORD.model_copy(update={"status": "queued"})
    other = WORKER_TASK_RECORD.model_copy(update={"task_id": "K-2", "status": "running"})
    await store.upsert(queued)
    await store.upsert(other)
    assert await store.running() == [queued, other]
    await store.upsert(WORKER_TASK_RECORD)
    assert await store.get(WORKER_TASK_RECORD.task_id) == WORKER_TASK_RECORD
    assert await store.running() == [other]
    assert await store.get("K-404") is None


def task(
    task_id: str, conversation_id: str, created_ts: float, finished_ts: float | None, **fields
) -> WorkerTaskRecord:
    return WORKER_TASK_RECORD.model_copy(
        update={
            "task_id": task_id,
            "conversation_id": conversation_id,
            "created_ts": created_ts,
            "finished_ts": finished_ts,
            **fields,
        }
    )


async def test_for_conversation_and_finished_since(database: Database):
    store = TaskStore(database)
    own = task("K-1", "C-1", 1_000.0, None, status="running")
    inside = task("K-2", "C-0", 900.0, 1_050.0)
    after = task("K-3", "C-0", 950.0, 1_300.0)
    for record in (own, inside, after):
        await store.upsert(record)
    assert await store.for_conversation("C-1", 1_000.0, 1_100.0) == [inside, own]
    assert await store.finished_since(1_000.0) == [inside, after]
    assert await store.finished_since(1_050.0) == [after]


async def test_ungisted_done_and_mark_gisted(database: Database):
    store = TaskStore(database)
    failed = task("K-2", "C-1", 1_000.0, 1_010.0, status="failed")
    gisted = WORKER_TASK_RECORD_V2.model_copy(update={"task_id": "K-3"})
    for record in (WORKER_TASK_RECORD, failed, gisted):
        await store.upsert(record)
    assert await store.ungisted_done() == [WORKER_TASK_RECORD]
    await store.mark_gisted(WORKER_TASK_RECORD.task_id)
    assert await store.ungisted_done() == []
    assert (await store.get(WORKER_TASK_RECORD.task_id)).gisted_ts is not None
    assert await store.get("K-3") == gisted
