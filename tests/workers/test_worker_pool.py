import asyncio
from collections import defaultdict
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import TaskPort, WorkerEvent, WorkerTaskRecord
from jarvis.cores import CoreNames
from jarvis.memory.task_store import TaskStore
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.workers import WorkerPool
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_runner import EscalationRunner
from jarvis.workers.task_worker import TaskWorker
from tests.fakes import FakeClaudeGateway
from tests.workers.samples import ANSWER, answer_reply, long_reply, reply, request

ESCALATION = EscalationRequest(
    origin_role="lessons",
    origin_job_id="J-7",
    question="Is the rule about summaries still violated?",
    evidence="T-2 and T-9.",
)
ESCALATION_ID = ESCALATION.escalation_id


class HangingEscalations:
    """`EscalationRunner` stand-in whose runs signal `started` and then wait forever."""

    def __init__(self):
        self.started = asyncio.Event()

    async def run(self, request: EscalationRequest):
        """Signals `started` and waits forever."""
        self.started.set()
        await asyncio.Event().wait()


class GatedWorker:
    """`TaskWorker` stand-in whose runs wait for a per-task gate and then answer."""

    def __init__(self):
        self.gates: defaultdict[str, asyncio.Event] = defaultdict(asyncio.Event)
        self.started: list[str] = []
        self.failing: set[str] = set()

    async def run(self, record: WorkerTaskRecord) -> WorkerTaskRecord:
        """Waits for the gate of the task, then answers or raises."""
        self.started.append(record.task_id)
        await self.gates[record.task_id].wait()
        if record.task_id in self.failing:
            raise TimeoutError("wiki read timed out\nsecond line")
        return record.model_copy(update={"speech": "Done.", "detail": "d", "cost_usd": 0.2})

    async def interrupt(self, task_id: str):
        """Does nothing."""


@pytest.fixture
def gateway() -> FakeClaudeGateway:
    return FakeClaudeGateway()


@pytest.fixture
async def bus() -> EventBus:
    return EventBus(asyncio.get_running_loop())


@pytest.fixture
def escalations(
    gateway: FakeClaudeGateway, tmp_path: Path, config: JarvisConfig
) -> EscalationRunner:
    return EscalationRunner(
        gateway,
        tmp_path / "escalation.md",
        tmp_path / "escalation",
        config.workers.escalation_budget_usd,
    )


def pool_of(
    worker, escalations, tasks, gateway, bus, config: JarvisConfig, cores: CoreNames | None = None
) -> WorkerPool:
    return WorkerPool(
        worker, escalations, tasks, gateway, bus, config.workers, cores or CoreNames()
    )


async def take(stream, n: int) -> list[WorkerEvent]:
    return [await asyncio.wait_for(anext(stream), 1.0) for _ in range(n)]


async def until(condition):
    async with asyncio.timeout(1.0):
        while not condition():
            await asyncio.sleep(0.001)


async def settle():
    await asyncio.sleep(0.05)


async def test_finished_task_publishes_its_speech_unchanged(
    config, context, tasks: TaskStore, gateway, bus, escalations
):
    gateway.script("worker", answer_reply(cost=0.3))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir)
    pool: TaskPort = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    queued = await pool.submit(request())
    assert queued.status == "queued"
    events = await take(stream, 3)
    assert [e.status for e in events] == ["queued", "running", "done"]
    assert [e.priority for e in events] == [2, 2, 3]
    done = events[-1]
    assert done.speech == ANSWER["speech"]
    assert done.sources == ANSWER["sources"]
    assert done.cost_usd == 0.3
    assert done.summary == "done: What does the wiki say about ambiguity aversion?"
    assert done.core == "Core 1"
    stored = await tasks.get("K-1")
    assert stored.status == "done"
    assert stored.speech == ANSWER["speech"]
    assert stored.injected_ids == ["M-1"]
    assert pool.running() == []


async def test_all_lists_every_accepted_task_with_the_self_that_started_it(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request("K-1"))
    await pool.submit(request("K-2").model_copy(update={"started_by": "reflection"}))
    worker.gates["K-1"].set()
    events = await take(stream, 5)
    await until(lambda: [r.task_id for r in pool.running()] == ["K-2"])
    assert [(r.task_id, r.status, r.started_by) for r in pool.all()] == [
        ("K-1", "done", "quick"),
        ("K-2", "running", "reflection"),
    ]
    assert [(e.task_id, e.started_by) for e in events if e.status == "queued"] == [
        ("K-1", "quick"),
        ("K-2", "reflection"),
    ]
    assert (await tasks.get("K-2")).started_by == "reflection"


async def test_pool_runs_at_most_max_concurrent_and_queues_the_rest(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    for task_id in ["K-1", "K-2", "K-3"]:
        await pool.submit(request(task_id))
    await until(lambda: len(worker.started) == 2)
    await settle()
    assert worker.started == ["K-1", "K-2"]
    assert [(r.task_id, r.status) for r in pool.running()] == [
        ("K-1", "running"),
        ("K-2", "running"),
        ("K-3", "queued"),
    ]
    assert {r.task_id: r.status for r in await tasks.running()} == {
        "K-1": "running",
        "K-2": "running",
        "K-3": "queued",
    }
    worker.gates["K-1"].set()
    await until(lambda: len(worker.started) == 3)
    assert (await tasks.get("K-1")).status == "done"
    await pool.close()


async def test_a_finished_task_frees_its_core_for_the_next_task(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    cores = CoreNames()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config, cores)
    first = await pool.submit(request("K-1"))
    second = await pool.submit(request("K-2"))
    assert (first.core, second.core) == ("Core 1", "Core 2")
    await until(lambda: len(worker.started) == 2)
    worker.gates["K-1"].set()
    await until(lambda: cores.snapshot() == {"K-2": 2})
    third = await pool.submit(request("K-3"))
    assert third.core == "Core 1"
    await pool.close()


async def test_events_and_running_records_carry_the_core_and_no_task_id_in_the_summary(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request("K-1"))
    [event] = await take(stream, 1)
    assert event.core == "Core 1"
    assert "K-" not in event.summary
    assert [record.core for record in pool.running()] == ["Core 1"]
    await pool.close()


async def test_a_refused_resubmit_returns_its_restored_core(
    config, tasks: TaskStore, gateway, bus, escalations
):
    gateway.denied.add("worker")
    cores = CoreNames()
    cores.restore({"K-1": 1})
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config, cores)
    assert (await pool.submit(request("K-1"))).status == "failed"
    assert cores.snapshot() == {}


async def test_failed_task_publishes_an_error_line_at_priority_2(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.failing.add("K-1")
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    *_, failed = await take(stream, 3)
    assert failed.status == "failed"
    assert failed.priority == 2
    assert failed.error == "TimeoutError: wiki read timed out"
    stored = await tasks.get("K-1")
    assert stored.status == "failed"
    assert stored.finished_ts is not None


async def test_submit_refuses_at_the_daily_cap(config, tasks: TaskStore, gateway, bus, escalations):
    gateway.denied.add("worker")
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    events = bus.subscribe(WorkerEvent)
    record = await pool.submit(request())
    await settle()
    assert record.status == "failed"
    assert record.error == "daily worker budget reached"
    assert worker.started == []
    assert pool.running() == []
    events.close()
    assert [event async for event in events] == []


async def test_submit_reports_a_usage_pause(config, tasks: TaskStore, gateway, bus, escalations):
    gateway.available = False
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    events = bus.subscribe(WorkerEvent)
    record = await pool.submit(request())
    await settle()
    assert record.status == "failed"
    assert record.error == "usage paused"
    assert worker.started == []
    assert gateway.opens == []
    assert pool.running() == []
    events.close()
    assert [event async for event in events] == []


async def test_a_limit_during_a_task_fails_it_as_a_usage_pause(
    config, tasks: TaskStore, gateway, bus, escalations
):
    class PausedWorker:
        """Worker whose run meets the usage limit."""

        async def run(self, record: WorkerTaskRecord) -> WorkerTaskRecord:
            """Raises the refusal."""
            raise UsagePausedError("Claude usage is spent.")

        async def interrupt(self, task_id: str):
            """Does nothing."""

    pool = pool_of(PausedWorker(), escalations, tasks, gateway, bus, config)
    await pool.submit(request())
    async with asyncio.timeout(1.0):
        while (await tasks.get("K-1")).status != "failed":
            await asyncio.sleep(0.001)
    stored = await tasks.get("K-1")
    assert stored.error == "usage paused"
    assert stored.finished_ts is not None


async def test_escalate_reports_a_usage_pause(
    config, tasks: TaskStore, gateway, bus, escalations
):
    gateway.available = False
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    with pytest.raises(RuntimeError, match="usage paused"):
        await pool.escalate(ESCALATION)
    stored = await tasks.get(ESCALATION_ID)
    assert (stored.status, stored.error) == ("failed", "usage paused")


async def test_cancel_interrupts_the_running_session(
    config, context, tasks: TaskStore, gateway, bus, escalations
):
    gateway.script("worker", long_reply())
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    while not gateway.sessions:
        await asyncio.sleep(0)
    assert await pool.cancel("K-1")
    [session] = gateway.sessions
    assert session.interrupts == 1
    assert session.closed
    assert [e.status for e in await take(stream, 3)] == ["queued", "running", "cancelled"]
    assert (await tasks.get("K-1")).status == "cancelled"
    assert pool.running() == []
    assert not await pool.cancel("K-1")


async def test_cancel_removes_a_queued_task(config, tasks: TaskStore, gateway, bus, escalations):
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    for task_id in ["K-1", "K-2", "K-3"]:
        await pool.submit(request(task_id))
    await until(lambda: len(worker.started) == 2)
    assert await pool.cancel("K-3")
    worker.gates["K-1"].set()
    await until(lambda: "K-1" not in [r.task_id for r in pool.running()])
    await settle()
    assert worker.started == ["K-1", "K-2"]
    assert (await tasks.get("K-3")).status == "cancelled"
    await pool.close()
    assert (await tasks.get("K-2")).status == "cancelled"


async def test_escalation_is_stored_and_metered_as_escalation(
    config, tasks: TaskStore, gateway, bus, escalations
):
    gateway.script("escalation", reply("Yes, twice this week.", cost=0.5))
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    events = bus.subscribe(WorkerEvent)
    result = await pool.escalate(ESCALATION)
    assert result.answer == "Yes, twice this week."
    assert [(o["role"], o["job_id"]) for o in gateway.opens] == [("escalation", ESCALATION_ID)]
    stored = await tasks.get(ESCALATION_ID)
    assert stored.kind == "research"
    assert stored.status == "done"
    assert stored.cost_usd == 0.5
    assert stored.detail == "Escalated by lessons job J-7.\n\nYes, twice this week."
    events.close()
    assert [event async for event in events] == []


async def test_completed_escalation_returns_its_stored_answer(
    config, tasks: TaskStore, gateway, bus, escalations
):
    gateway.script("escalation", reply("Yes, twice this week.", cost=0.5))
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    first = await pool.escalate(ESCALATION)
    gateway.denied.add("escalation")
    again = await pool.escalate(ESCALATION)
    assert again == first
    assert len(gateway.opens) == 1
    assert (await tasks.get(ESCALATION_ID)).status == "done"


async def test_cancelled_escalation_is_stored_cancelled(
    config, tasks: TaskStore, gateway, bus
):
    escalations = HangingEscalations()
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    run = asyncio.create_task(pool.escalate(ESCALATION))
    await asyncio.wait_for(escalations.started.wait(), 1.0)
    assert (await tasks.get(ESCALATION_ID)).status == "running"
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    stored = await tasks.get(ESCALATION_ID)
    assert stored.status == "cancelled"
    assert stored.finished_ts is not None


async def test_escalation_refused_at_the_daily_cap(
    config, tasks: TaskStore, gateway, bus, escalations
):
    gateway.denied.add("escalation")
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    with pytest.raises(RuntimeError, match="daily escalation budget reached"):
        await pool.escalate(ESCALATION)
    assert gateway.opens == []
    assert (await tasks.get(ESCALATION_ID)).status == "failed"
