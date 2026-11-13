import asyncio
import contextlib
from datetime import datetime

from jarvis.contracts import Briefing, Intention, TaskRequest, WorkerTaskRecord
from jarvis.heartbeat.quiet_hours import QuietHours
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from jarvis.night.night_runner import MAX_POLLS, NIGHT_DONE, NIGHT_QUESTION, NightRunner

NOW = 1_800_000_000.0
QUIET = QuietHours("22:00", "06:00")


class FakeTasks:
    """Returns the task records the fake submit stored."""

    def __init__(self) -> None:
        self.records: dict[str, WorkerTaskRecord] = {}

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Returns the record of `task_id`, or None when it is absent."""
        return self.records.get(task_id)


class FakeSubmit:
    """Stores a task record in the given status and keeps every request."""

    def __init__(self, tasks: FakeTasks, status: str) -> None:
        self.tasks = tasks
        self.status = status
        self.requests: list[TaskRequest] = []

    async def __call__(self, request: TaskRequest) -> WorkerTaskRecord:
        """Stores and returns the record of `request` in the fixed status."""
        self.requests.append(request)
        record = WorkerTaskRecord(
            **request.model_dump(exclude={"session_id"}),
            session_id="S-1",
            status=self.status,
            started_ts=None,
            finished_ts=None,
            speech="an answer" if self.status == "done" else None,
            detail=None,
            sources=[],
            cost_usd=None,
            error=None,
            injected_ids=[],
        )
        self.tasks.records[record.task_id] = record
        return record


class FakeWriter:
    """Records every briefing write and signals when one happens."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str], float]] = []
        self.written = asyncio.Event()

    async def write(self, day: str, task_ids: list[str], now: float) -> Briefing:
        """Records the call and returns a briefing of `day`."""
        self.calls.append((day, list(task_ids), now))
        self.written.set()
        return Briefing(day=day, text="the facts", created_ts=now)


class FixedTime:
    """Returns the same local moment for every timestamp."""

    def __init__(self, local: datetime) -> None:
        self._local = local

    def local(self, ts: float) -> datetime:
        """Returns the fixed local moment."""
        return self._local


class FakeSleep:
    """Counts its calls and returns at once."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, seconds: float) -> None:
        """Counts one sleep."""
        self.calls += 1


async def add_question(store: IntentionStore, intention_id: str, text: str, created: float):
    await store.add(
        Intention(
            intention_id=intention_id,
            kind="night",
            text=text,
            trigger="night",
            due_ts=None,
            cue=None,
            status="open",
            created_ts=created,
            turn_id="T-1",
        )
    )


def runner(
    database: Database,
    tasks: FakeTasks,
    submit: FakeSubmit,
    writer: FakeWriter,
    local: datetime,
    sleep: FakeSleep,
) -> NightRunner:
    return NightRunner(
        IntentionStore(database),
        tasks,
        submit,
        writer,
        QUIET,
        FixedTime(local),
        clock=lambda: NOW,
        sleep=sleep,
    )


async def test_pursue_starts_one_held_read_only_worker_per_night_question(database: Database):
    intentions = IntentionStore(database)
    await add_question(intentions, "I-1", "is the lease fair?", 1.0)
    await add_question(intentions, "I-2", "which mover is best?", 2.0)
    tasks = FakeTasks()
    submit = FakeSubmit(tasks, "done")
    night = runner(
        database, tasks, submit, FakeWriter(), datetime(2026, 11, 13, 23, 0), FakeSleep()
    )
    await night.pursue()
    assert len(submit.requests) == 2
    for request in submit.requests:
        assert request.writes == []
        assert request.deliver == "on_ask"
        assert request.kind == "research"
        assert request.question == NIGHT_QUESTION.format(question=request.said)
        assert request.done_when == NIGHT_DONE
        assert request.started_by == "quick"
        assert request.conversation_id is None
        assert request.origin_turn_id == "T-1"
        assert request.created_ts == NOW
    assert await intentions.night() == []
    rows = await database.run(
        lambda connection: connection.execute(
            "SELECT intention_id, task_id FROM intentions"
        ).fetchall()
    )
    assert {row["intention_id"]: row["task_id"] for row in rows} == {
        "I-1": submit.requests[0].task_id,
        "I-2": submit.requests[1].task_id,
    }


async def test_a_night_without_questions_is_briefed_at_once(database: Database):
    tasks = FakeTasks()
    writer = FakeWriter()
    night = runner(
        database,
        tasks,
        FakeSubmit(tasks, "done"),
        writer,
        datetime(2026, 11, 13, 23, 0),
        FakeSleep(),
    )
    await night.pursue()
    run = asyncio.create_task(night.run())
    await asyncio.wait_for(writer.written.wait(), 1)
    run.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await run
    assert writer.calls == [("2026-11-13", [], NOW)]


async def test_run_writes_the_briefing_once_every_task_ended(database: Database):
    await add_question(IntentionStore(database), "I-1", "is the lease fair?", 1.0)
    tasks = FakeTasks()
    submit = FakeSubmit(tasks, "done")
    writer = FakeWriter()
    sleep = FakeSleep()
    night = runner(
        database, tasks, submit, writer, datetime(2026, 11, 13, 23, 0), sleep
    )
    await night.pursue()
    run = asyncio.create_task(night.run())
    await asyncio.wait_for(writer.written.wait(), 1)
    run.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await run
    assert len(writer.calls) == 1
    assert writer.calls[0] == ("2026-11-13", [submit.requests[0].task_id], NOW)
    assert sleep.calls == 0


async def test_run_writes_the_briefing_when_quiet_hours_end(database: Database):
    await add_question(IntentionStore(database), "I-1", "is the lease fair?", 1.0)
    tasks = FakeTasks()
    submit = FakeSubmit(tasks, "running")
    writer = FakeWriter()
    sleep = FakeSleep()
    night = runner(
        database, tasks, submit, writer, datetime(2026, 11, 13, 12, 0), sleep
    )
    await night.pursue()
    run = asyncio.create_task(night.run())
    await asyncio.wait_for(writer.written.wait(), 1)
    run.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await run
    assert len(writer.calls) == 1
    assert sleep.calls == 0


async def test_wait_ends_after_max_polls_when_tasks_never_end_and_the_clock_stands_still(
    database: Database,
):
    tasks = FakeTasks()
    submit = FakeSubmit(tasks, "running")
    sleep = FakeSleep()
    night = runner(
        database,
        tasks,
        submit,
        FakeWriter(),
        datetime(2026, 11, 13, 23, 0),
        sleep,
    )
    request = TaskRequest(
        task_id="K-1",
        conversation_id=None,
        origin_turn_id=None,
        question="is the lease fair?",
        kind="research",
        effort="medium",
        created_ts=NOW,
        started_by="quick",
    )
    await submit(request)
    await night._wait(["K-1"])
    assert sleep.calls == MAX_POLLS
