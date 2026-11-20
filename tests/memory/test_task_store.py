from jarvis.contracts import Evidence, PlaceNote, WorkerTaskRecord
from jarvis.memory.database import Database
from jarvis.memory.task_store import TASK_KIND, TaskStore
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


async def test_a_new_task_stores_the_fixed_kind(database: Database):
    store = TaskStore(database)
    await store.upsert(WORKER_TASK_RECORD)
    kind = await database.run(
        lambda connection: connection.execute(
            "SELECT kind FROM worker_tasks WHERE task_id = ?", (WORKER_TASK_RECORD.task_id,)
        ).fetchone()["kind"]
    )
    assert kind == TASK_KIND


async def test_an_upsert_keeps_a_stored_kind(database: Database):
    await database.run(
        lambda connection: connection.execute(
            "INSERT INTO worker_tasks (task_id, kind, question, effort, status, created_ts) "
            "VALUES ('K-9', 'code', 'Change the parser.', 'low', 'running', 1.0)"
        )
    )
    store = TaskStore(database)
    await store.upsert(
        WORKER_TASK_RECORD.model_copy(update={"task_id": "K-9", "status": "done"})
    )
    row = await database.run(
        lambda connection: connection.execute(
            "SELECT kind, status FROM worker_tasks WHERE task_id = 'K-9'"
        ).fetchone()
    )
    assert (row["kind"], row["status"]) == ("code", "done")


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


async def test_the_brief_and_session_fields_round_trip(database: Database):
    store = TaskStore(database)
    record = WORKER_TASK_RECORD.model_copy(
        update={
            "said": "look it up",
            "done_when": "a link",
            "cwd": "/tmp/x",
            "writes": ["a.md"],
            "deliver": "on_ask",
            "session_id": "S-9",
            "round": 2,
            "model": "sonnet",
            "owner_started": True,
            "screen": True,
            "worker_type": "email-drafts",
            "skills": ["probe-skill", "pdf-notes"],
            "evidence": [Evidence(path="a.md", line=1, quote="q")],
            "evidence_note": "1 of 1 found",
            "evidence_misses": ["r"],
            "places": [PlaceNote(path="a.md", what="notes")],
            "held": True,
        }
    )
    await store.upsert(record)
    stored = await store.get("K-1")
    assert stored == record
    assert (
        stored.model,
        stored.round,
        stored.owner_started,
        stored.screen,
        stored.worker_type,
        stored.skills,
    ) == ("sonnet", 2, True, True, "email-drafts", ["probe-skill", "pdf-notes"])


async def test_a_persistent_record_reads_back_persistent(database: Database):
    store = TaskStore(database)
    record = WORKER_TASK_RECORD.model_copy(update={"status": "waiting", "persistent": True})
    await store.upsert(record)
    stored = await store.get("K-1")
    assert stored.persistent is True
    assert stored.status == "waiting"


async def test_type_uses_give_each_types_latest_start(database: Database):
    store = TaskStore(database)
    records = (
        task("K-1", "C-1", 100.0, None, worker_type="email-drafts"),
        task("K-2", "C-1", 300.0, None, worker_type="email-drafts"),
        task("K-3", "C-1", 200.0, None, worker_type="derivation-review"),
        task("K-4", "C-1", 400.0, None),
        task("K-5", "C-1", 500.0, None, skills=["email-drafts", "mail-triage"]),
    )
    for record in records:
        await store.upsert(record)
    assert await store.type_uses() == {
        "email-drafts": 500.0,
        "derivation-review": 200.0,
        "mail-triage": 500.0,
    }


async def test_held_returns_only_held_results(database: Database):
    store = TaskStore(database)
    late = task("K-2", "C-1", 2.0, None, held=True)
    early = task("K-1", "C-1", 1.0, None, held=True)
    other = task("K-3", "C-1", 3.0, None)
    for record in (late, other, early):
        await store.upsert(record)
    assert [held_task.task_id for held_task in await store.held()] == ["K-1", "K-2"]


async def test_session_returns_the_stored_id_or_none(database: Database):
    store = TaskStore(database)
    await store.upsert(task("K-1", "C-1", 1.0, None, session_id="S-1"))
    await store.upsert(task("K-2", "C-1", 2.0, None))
    assert await store.session("K-1") == "S-1"
    assert await store.session("K-2") is None
    assert await store.session("K-404") is None
