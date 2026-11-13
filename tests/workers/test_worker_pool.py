import asyncio
import importlib.util
import inspect
import json
from collections import defaultdict
from pathlib import Path

import pytest
from loguru import logger

import jarvis
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import Evidence, TaskPort, WorkerEvent, WorkerNotice, WorkerTaskRecord
from jarvis.cores import CoreNames
from jarvis.memory.task_store import TaskStore
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.workers import WorkerPool
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_runner import EscalationRunner
from jarvis.workers.task_worker import RESTART_PROMPT, TaskWorker
from jarvis.workers.worker_pool import RELAUNCH_PROMPT
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail, RunTool
from tests.turns.fakes import drain
from tests.workers.samples import (
    ANSWER,
    answer_reply,
    echoed,
    long_reply,
    reply,
    request,
    running,
)

ESCALATION = EscalationRequest(
    origin_role="lessons",
    origin_job_id="J-7",
    question="Is the rule about summaries still violated?",
    evidence="T-2 and T-9.",
)
ESCALATION_ID = ESCALATION.escalation_id


GATE_S = 10.0
HANG_S = 60.0
BRIEF = "Question: What does the wiki say about ambiguity aversion?"


class HangingEscalations:
    """`EscalationRunner` stand-in whose runs signal `started` and then wait forever."""

    def __init__(self):
        self.started = asyncio.Event()

    async def run(self, request: EscalationRequest):
        """Signals `started` and waits forever."""
        self.started.set()
        await asyncio.wait_for(asyncio.Event().wait(), HANG_S)


class GatedWorker:
    """`TaskWorker` stand-in whose runs wait for a per-task gate and then answer."""

    def __init__(self):
        self.gates: defaultdict[str, asyncio.Event] = defaultdict(asyncio.Event)
        self.started: list[str] = []
        self.failing: set[str] = set()
        self.questions = None

    def bind(self, questions):
        """Takes the pool's questions object."""
        self.questions = questions

    async def run(
        self,
        record: WorkerTaskRecord,
        prompt: str | None = None,
        inbox: list[str] | None = None,
    ) -> WorkerTaskRecord:
        """Waits for the gate of the task, then answers or raises."""
        self.started.append(record.task_id)
        await asyncio.wait_for(self.gates[record.task_id].wait(), GATE_S)
        if record.task_id in self.failing:
            raise TimeoutError("wiki read timed out\nsecond line")
        return record.model_copy(update={"speech": "Done.", "detail": "d", "cost_usd": 0.2})

    async def interrupt(self, task_id: str):
        """Does nothing."""

    def session(self, task_id: str):
        """Has no session."""
        return None

    async def close(self, task_id: str):
        """Does nothing."""


class EvidenceWorker(GatedWorker):
    """`GatedWorker` whose run answers with one quote."""

    async def run(
        self,
        record: WorkerTaskRecord,
        prompt: str | None = None,
        inbox: list[str] | None = None,
    ) -> WorkerTaskRecord:
        """Waits for the gate, then answers with one quote."""
        await asyncio.wait_for(self.gates[record.task_id].wait(), GATE_S)
        return record.model_copy(
            update={
                "evidence": [Evidence(path="notes.md", line=2, quote="The urn holds two balls.")],
                "speech": "Done.",
                "detail": "d",
                "cost_usd": 0.2,
            }
        )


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
    worker,
    escalations,
    tasks,
    gateway,
    bus,
    config: JarvisConfig,
    cores: CoreNames | None = None,
    root: Path | None = None,
    finish=None,
    default_model: str | None = None,
) -> WorkerPool:
    return WorkerPool(
        worker,
        escalations,
        tasks,
        gateway,
        bus,
        config.workers,
        cores or CoreNames(),
        root=root,
        finish=finish,
        default_model=default_model,
    )


async def take(stream, n: int) -> list[WorkerEvent]:
    return [await asyncio.wait_for(anext(stream), 1.0) for _ in range(n)]


async def until(condition):
    async with asyncio.timeout(1.0):
        while not condition():
            await asyncio.sleep(0)


async def settle():
    await drain()


async def test_finished_task_publishes_its_speech_unchanged(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script("worker", echoed(BRIEF, answer_reply(cost=0.3)))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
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


async def test_the_done_event_carries_the_evidence_note(
    config, tasks: TaskStore, gateway, bus, escalations, tmp_path: Path
):
    (tmp_path / "notes.md").write_text("Line one.\nThe urn holds two balls.\n")
    worker = EvidenceWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config, root=tmp_path)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    *_, done = await take(stream, 3)
    assert done.evidence_note == "1 of 1 quotes found in their files"
    assert done.evidence_misses == []
    stored = await tasks.get("K-1")
    assert (stored.evidence_note, stored.evidence_misses) == (
        "1 of 1 quotes found in their files",
        [],
    )


async def test_an_on_ask_result_is_held(config, tasks: TaskStore, gateway, bus, escalations):
    worker = GatedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request().model_copy(update={"deliver": "on_ask"}))
    async with asyncio.timeout(1.0):
        while (await tasks.get("K-1")).status != "done":
            await asyncio.sleep(0)
    assert (await tasks.get("K-1")).held is True
    assert [record.task_id for record in await tasks.held()] == ["K-1"]
    await pool.release("K-1")
    assert (await tasks.get("K-1")).held is False
    assert await tasks.held() == []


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


async def test_events_carry_the_task_model_or_the_default(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.gates["K-1"].set()
    worker.gates["K-2"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config, default_model="opus")
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request("K-1"))
    await pool.submit(request("K-2").model_copy(update={"model": "haiku"}))
    models: defaultdict[str, set[str | None]] = defaultdict(set)
    for event in await take(stream, 6):
        models[event.task_id].add(event.model)
    assert dict(models) == {"K-1": {"opus"}, "K-2": {"haiku"}}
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

        questions = None

        def bind(self, questions):
            """Takes the pool's questions object."""
            self.questions = questions

        async def run(
            self,
            record: WorkerTaskRecord,
            prompt: str | None = None,
            inbox: list[str] | None = None,
        ) -> WorkerTaskRecord:
            """Raises the refusal."""
            raise UsagePausedError("Claude usage is spent.")

        async def interrupt(self, task_id: str):
            """Does nothing."""

        def session(self, task_id: str):
            """Has no session."""
            return None

        async def close(self, task_id: str):
            """Does nothing."""

    pool = pool_of(PausedWorker(), escalations, tasks, gateway, bus, config)
    await pool.submit(request())
    async with asyncio.timeout(1.0):
        while (await tasks.get("K-1")).status != "failed":
            await asyncio.sleep(0)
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


async def test_cancel_closes_the_session_of_a_running_task(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script("worker", echoed(BRIEF, long_reply()))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await until(lambda: bool(gateway.sessions))
    assert await pool.cancel("K-1")
    [session] = gateway.sessions
    assert session.interrupts == 1
    assert session.closed
    assert not worker.session("K-1").opened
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


async def test_two_messages_during_a_round_join_it_and_publish_one_result(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gate = asyncio.Event()

    async def hold_open(data: dict):
        await asyncio.wait_for(gate.wait(), GATE_S)

    gateway.script(
        "worker",
        echoed(
            BRIEF,
            [RunTool("Read", hold_open, {"file_path": "/notes/a.md"}), *answer_reply(cost=0.1)],
        ),
        echoed("[Jarvis] First note.", answer_reply(cost=0.2)),
        echoed("[Jarvis] Second note.", answer_reply(cost=0.3)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await until(lambda: bool(gateway.sessions) and bool(gateway.sessions[0].prompts))
    line = (
        "Sent to K-1; it reads it at its next step, and its reply comes with this "
        "round's result."
    )
    assert await pool.message("K-1", "First note.") == line
    assert await pool.message("K-1", "Second note.") == line
    gate.set()
    events = await take(stream, 3)
    assert [e.status for e in events] == ["queued", "running", "done"]
    assert [e.round for e in events] == [1, 1, 1]
    [session] = gateway.sessions
    assert session.prompts == [BRIEF, "[Jarvis] First note.", "[Jarvis] Second note."]
    assert pool._active == {}
    assert pool.running() == []


async def test_a_message_after_done_starts_the_next_round_number_from_the_ledger(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed("[Jarvis] Second page.", answer_reply(cost=0.2)),
        echoed("[Jarvis] Third page.", answer_reply(cost=0.3)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request("K-x"))
    events = await take(stream, 3)
    assert await pool.message("K-x", "Second page.") == (
        "Sent to K-x; its reply comes back like a result."
    )
    events += await take(stream, 2)
    await until(lambda: "K-x" not in pool._active)
    assert await pool.message("K-x", "Third page.") == (
        "Sent to K-x; its reply comes back like a result."
    )
    events += await take(stream, 2)
    done = [event for event in events if event.status == "done"]
    assert [event.round for event in done] == [1, 2, 3]
    keys = [
        event.task_id if event.round == 1 else f"{event.task_id}#{event.round}"
        for event in done
    ]
    assert keys == ["K-x", "K-x#2", "K-x#3"]


async def test_a_message_to_an_unknown_task_says_so(
    config, tasks: TaskStore, gateway, bus, escalations
):
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    assert await pool.message("K-9", "Hello.") == "Task K-9 is unknown."


async def test_steer_sends_the_owners_words_and_tells_system_2(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    prompt = "[Jarvis] Maya writes to you directly: use the 2024 figures"
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed(prompt, answer_reply(cost=0.2)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    notices = aiter(bus.subscribe(WorkerNotice))
    line = await pool.steer("K-1", "use the 2024 figures", "Maya")
    notice = await asyncio.wait_for(anext(notices), 1.0)
    assert (notice.kind, notice.text) == (
        "owner_message",
        "Maya wrote to Core 1: use the 2024 figures",
    )
    assert line.startswith("Sent to K-1")
    *_, done = await take(stream, 2)
    [session] = gateway.sessions
    assert session.prompts == [BRIEF, prompt]
    assert done.by_owner is True
    assert done.deliver == "now"
    assert (await tasks.get("K-1")).held is True


async def test_steer_reaches_a_writing_task(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy, tmp_path: Path
):
    prompt = "[Jarvis] Maya writes to you directly: use the 2024 figures"
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed(prompt, answer_reply(cost=0.2)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request().model_copy(update={"writes": [str(tmp_path)]}))
    await take(stream, 3)
    assert await pool.steer("K-1", "use the 2024 figures", "Maya") == (
        "Sent to K-1; its reply comes back like a result."
    )
    await take(stream, 2)
    [session] = gateway.sessions
    assert session.prompts == [BRIEF, prompt]


async def test_steer_to_an_unknown_task_publishes_nothing(
    config, tasks: TaskStore, gateway, bus, escalations
):
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    notices = bus.subscribe(WorkerNotice)
    assert await pool.steer("K-9", "Hello.", "Maya") == "Task K-9 is unknown."
    await settle()
    notices.close()
    assert [notice async for notice in notices] == []


async def test_a_round_jarvis_starts_after_an_owner_round_is_delivered_now(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    owner_prompt = "[Jarvis] Maya writes to you directly: use the 2024 figures"
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed(owner_prompt, answer_reply(cost=0.2)),
        echoed("[Jarvis] add the 2023 row", answer_reply(cost=0.3)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    await pool.steer("K-1", "use the 2024 figures", "Maya")
    *_, owner_done = await take(stream, 2)
    assert owner_done.by_owner is True
    assert owner_done.deliver == "now"
    assert (await tasks.get("K-1")).held is True
    await pool.message("K-1", "add the 2023 row")
    *_, later_done = await take(stream, 2)
    assert later_done.by_owner is False
    assert later_done.deliver == "now"
    stored = await tasks.get("K-1")
    assert stored.deliver == "now"
    assert stored.held is False


async def test_the_owner_round_of_a_running_task_is_held(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gate = asyncio.Event()

    async def hold_open(data: dict):
        await asyncio.wait_for(gate.wait(), GATE_S)

    owner_prompt = "[Jarvis] Maya writes to you directly: use the 2024 figures"
    gateway.script(
        "worker",
        echoed(
            BRIEF,
            [RunTool("Read", hold_open, {"file_path": "/notes/a.md"}), *answer_reply(cost=0.1)],
        ),
        echoed(owner_prompt, answer_reply(cost=0.2)),
        echoed("[Jarvis] add the 2023 row", answer_reply(cost=0.3)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await until(lambda: bool(gateway.sessions) and bool(gateway.sessions[0].prompts))
    await pool.steer("K-1", "use the 2024 figures", "Maya")
    gate.set()
    events = await take(stream, 3)
    assert [e.status for e in events] == ["queued", "running", "done"]
    assert events[-1].by_owner is True
    assert (await tasks.get("K-1")).held is True
    await pool.message("K-1", "add the 2023 row")
    *_, next_done = await take(stream, 2)
    assert next_done.by_owner is False


async def test_a_queued_tasks_first_round_is_delivered_normally(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    for task_id in ["K-1", "K-2", "K-3"]:
        await pool.submit(request(task_id))
    await until(lambda: len(worker.started) == 2)
    await settle()
    assert await pool.steer("K-3", "start with the budget", "Maya") == (
        "Sent to K-3; it reads it when it starts."
    )
    worker.gates["K-1"].set()
    await until(lambda: len(worker.started) == 3)
    worker.gates["K-3"].set()
    done = None
    async with asyncio.timeout(1.0):
        while done is None:
            event = await anext(stream)
            if event.task_id == "K-3" and event.status == "done":
                done = event
    assert done.by_owner is False
    assert (await tasks.get("K-3")).held is False
    await pool.close()


async def test_a_question_in_an_owner_round_carries_by_owner(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)

    async def ask(data: dict):
        await worker.questions.ask("K-1", "Core 1", "Which year?")

    answer_prompt = "[Jarvis] The answer to your question: Maya writes to you directly: use 2024"
    gateway.script(
        "worker",
        echoed(BRIEF, [RunTool("think", ask, {"question": "Which year?"}), *answer_reply()]),
        echoed(
            answer_prompt,
            [RunTool("think", ask, {"question": "Which year?"}), *answer_reply()],
        ),
    )
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    notices = aiter(bus.subscribe(WorkerNotice))
    await pool.submit(request())
    await until(lambda: bool(worker.questions.open("K-1")))
    assert await pool.steer("K-1", "use 2024", "Maya") == "Answered; Core 1 continues."
    await until(lambda: bool(worker.questions.open("K-1")))
    questions = []
    async with asyncio.timeout(1.0):
        while len(questions) < 2:
            notice = await anext(notices)
            if notice.kind == "question":
                questions.append(notice)
    assert [q.by_owner for q in questions] == [False, True]
    await pool.close()


async def test_steer_answers_an_open_question(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    cores = CoreNames()
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)

    async def ask(data: dict):
        await worker.questions.ask("K-1", "Core 1", "Which edition?")

    answer_prompt = "[Jarvis] The answer to your question: Maya writes to you directly: use 2024"
    gateway.script(
        "worker",
        echoed(BRIEF, [RunTool("think", ask, {"question": "Which edition?"}), *answer_reply()]),
        echoed(answer_prompt, answer_reply(cost=0.2)),
    )
    pool = pool_of(worker, escalations, tasks, gateway, bus, config, cores)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 2)
    await until(lambda: bool(worker.questions.open("K-1")))
    [waiting] = await take(stream, 1)
    assert waiting.status == "running"
    assert await pool.steer("K-1", "use 2024", "Maya") == "Answered; Core 1 continues."
    events = await take(stream, 2)
    assert [event.status for event in events] == ["running", "done"]
    assert events[-1].by_owner is True
    [session] = gateway.sessions
    assert session.prompts[1] == answer_prompt
    await pool.close()


async def test_a_failed_owner_round_carries_by_owner(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    owner_prompt = "[Jarvis] Maya writes to you directly: use the 2024 figures"
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed(owner_prompt, [Fail(RuntimeError("boom"))]),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    await pool.steer("K-1", "use the 2024 figures", "Maya")
    *_, failed = await take(stream, 2)
    assert failed.status == "failed"
    assert failed.by_owner is True


async def test_a_message_to_a_cancelled_task_says_so(
    config, tasks: TaskStore, gateway, bus, escalations
):
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    await pool.submit(request())
    assert await pool.cancel("K-1")
    assert await pool.message("K-1", "Hello.") == (
        "Task K-1 has cancelled; relaunch it or start a new task."
    )


async def test_cancel_closes_an_idle_session(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    assert await pool.cancel("K-1")
    [session] = gateway.sessions
    assert session.closed
    assert not worker.session("K-1").opened
    assert not await pool.cancel("K-1")


async def test_a_reloaded_request_with_a_session_resumes_with_the_restart_line(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    await tasks.upsert(running("K-1"))
    gateway.script("worker", echoed(f"[Jarvis] {RESTART_PROMPT}", answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request("K-1").model_copy(update={"session_id": "s-1"}))
    async with asyncio.timeout(1.0):
        while (await tasks.get("K-1")).status != "done":
            await asyncio.sleep(0)
    [opened] = gateway.opens
    assert opened["resume"] == "s-1"
    assert opened["persist"] is True
    [session] = gateway.sessions
    assert session.prompts == [f"[Jarvis] {RESTART_PROMPT}"]


async def test_a_workspace_replaces_the_cwd_and_the_write_roots(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy, tmp_path: Path
):
    tree = tmp_path / "tree"

    async def workspace(record: WorkerTaskRecord) -> Path:
        return tree

    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(
        gateway,
        context,
        config.workers,
        config.paths.wiki_dir,
        policy,
        bus=bus,
        workspace=workspace,
    )
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    [opened] = gateway.opens
    assert opened["cwd"] == tree
    assert opened["write_roots"] == [tree]


async def test_finish_runs_before_done(config, tasks: TaskStore, gateway, bus, escalations):
    seen: list[str] = []

    async def finish(record: WorkerTaskRecord) -> WorkerTaskRecord:
        seen.append(record.status)
        return record.model_copy(update={"detail": "checked by the owner", "error": None})

    worker = GatedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config, finish=finish)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    *_, done = await take(stream, 3)
    assert seen == ["running"]
    assert done.detail == "checked by the owner"
    assert (await tasks.get("K-1")).detail == "checked by the owner"


async def test_a_message_after_reload_finds_the_task_in_the_store(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    await tasks.upsert(
        running("K-1").model_copy(update={"status": "done", "finished_ts": 1_002.0})
    )
    gateway.script("worker", echoed("[Jarvis] One more thing.", answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    assert await pool.message("K-1", "One more thing.") == (
        "Sent to K-1; its reply comes back like a result."
    )
    assert [e.status for e in await take(stream, 2)] == ["running", "done"]
    [opened] = gateway.opens
    assert opened["resume"] == "s-1"
    [session] = gateway.sessions
    assert session.prompts == ["[Jarvis] One more thing."]
    assert [record.task_id for record in pool.all()] == ["K-1"]


async def test_the_core_stays_until_the_last_round_ends(
    config, tasks: TaskStore, gateway, bus, escalations
):
    class RoundGatedWorker:
        """Worker whose each round waits on its own gate, then answers."""

        def __init__(self):
            self.gates: dict[tuple[str, int], asyncio.Event] = {}
            self.started: list[tuple[str, int]] = []
            self.questions = None

        def bind(self, questions):
            """Takes the pool's questions object."""
            self.questions = questions

        def gate(self, task_id: str, round_: int) -> asyncio.Event:
            return self.gates.setdefault((task_id, round_), asyncio.Event())

        async def run(
            self,
            record: WorkerTaskRecord,
            prompt: str | None = None,
            inbox: list[str] | None = None,
        ) -> WorkerTaskRecord:
            self.started.append((record.task_id, record.round))
            await asyncio.wait_for(self.gate(record.task_id, record.round).wait(), GATE_S)
            return record.model_copy(update={"speech": "Done.", "detail": "d", "cost_usd": 0.1})

        async def interrupt(self, task_id: str):
            """Does nothing."""

        def session(self, task_id: str):
            """Has no session."""
            return None

        async def close(self, task_id: str):
            """Does nothing."""

    worker = RoundGatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request("K-1"))
    await until(lambda: worker.started == [("K-1", 1)])
    worker.gate("K-1", 1).set()
    await until(lambda: "K-1" not in pool._active)
    assert await pool.message("K-1", "More.") == (
        "Sent to K-1; its reply comes back like a result."
    )
    await until(lambda: worker.started == [("K-1", 1), ("K-1", 2)])
    second = await pool.submit(request("K-2"))
    assert second.core == "Core 2"
    worker.gate("K-1", 2).set()
    await until(lambda: "K-1" not in pool._active)
    await pool.close()


async def test_a_round_ending_with_an_open_question_waits(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    cores = CoreNames()
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)

    async def ask(data: dict):
        await worker.questions.ask("K-1", "Core 1", "Which edition?")

    gateway.script(
        "worker",
        echoed(BRIEF, [RunTool("think", ask, {"question": "Which edition?"}), *answer_reply()]),
        echoed(
            "[Jarvis] The answer to your question: The 2019 edition.",
            answer_reply(cost=0.2),
        ),
    )
    pool = pool_of(worker, escalations, tasks, gateway, bus, config, cores)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 2)
    await until(lambda: bool(worker.questions.open("K-1")))
    [waiting] = await take(stream, 1)
    assert waiting.status == "running"
    assert waiting.speech == ANSWER["speech"]
    stored = await tasks.get("K-1")
    assert stored.status == "running"
    assert stored.round == 1
    assert cores.snapshot() == {"K-1": 1}
    assert "K-1" not in pool._active
    assert await pool.answer("K-1", "The 2019 edition.") is True
    events = await take(stream, 2)
    assert [event.status for event in events] == ["running", "done"]
    assert events[-1].round == 2
    [session] = gateway.sessions
    assert session.prompts[1] == "[Jarvis] The answer to your question: The 2019 edition."
    await pool.close()


async def test_release_reads_a_held_task_from_the_store(
    config, tasks: TaskStore, gateway, bus, escalations
):
    await tasks.upsert(
        running("K-1").model_copy(
            update={"status": "done", "finished_ts": 1_002.0, "held": True}
        )
    )
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    assert (await tasks.get("K-1")).held is True
    await pool.release("K-1")
    assert (await tasks.get("K-1")).held is False
    assert [record.held for record in pool.all()] == [False]


async def test_get_reads_a_task_from_an_earlier_run(
    config, tasks: TaskStore, gateway, bus, escalations
):
    await tasks.upsert(
        running("K-1").model_copy(update={"status": "done", "finished_ts": 1_002.0})
    )
    pool = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    record = await pool.get("K-1")
    assert (record.task_id, record.status) == ("K-1", "done")
    assert await pool.get("K-9") is None


async def test_a_reload_keeps_the_round_number(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    await tasks.upsert(running("K-1"))
    gateway.script("worker", echoed(f"[Jarvis] {RESTART_PROMPT}", answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request("K-1").model_copy(update={"session_id": "s-1", "round": 3}))
    events = await take(stream, 3)
    assert [event.round for event in events] == [3, 3, 3]
    [opened] = gateway.opens
    assert opened["resume"] == "s-1"
    [session] = gateway.sessions
    assert session.prompts == [f"[Jarvis] {RESTART_PROMPT}"]


async def test_relaunch_resumes_at_the_new_effort_and_model(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script("worker", echoed(BRIEF, answer_reply(cost=0.1)))
    note = "The first answer was thin."
    prompt = RELAUNCH_PROMPT.format(effort="high", model="sonnet", writes="", note=f"{note} ")
    gateway.script("worker", echoed(f"[Jarvis] {prompt}", answer_reply(cost=0.2)))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    assert await pool.relaunch("K-1", "high", "sonnet", note) == (
        "Task K-1 starts again at effort high with sonnet; its result comes back like a result."
    )
    events = await take(stream, 2)
    assert [event.status for event in events] == ["running", "done"]
    assert events[-1].round == 2
    session_id = (await tasks.get("K-1")).session_id
    opened = gateway.opens[1]
    assert (opened["effort"], opened["model"], opened["resume"]) == (
        "high",
        "sonnet",
        session_id,
    )
    assert gateway.sessions[1].prompts == [f"[Jarvis] {prompt}"]


async def test_a_relaunch_with_writes_resumes_with_the_write_tools(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy, tmp_path: Path
):
    folder = tmp_path / "notes"
    folder.mkdir()
    gateway.script("worker", echoed(BRIEF, answer_reply(cost=0.1)))
    prompt = RELAUNCH_PROMPT.format(
        effort="high",
        model="sonnet",
        writes=f"You may now change files inside {folder}. ",
        note="",
    )
    gateway.script("worker", echoed(f"[Jarvis] {prompt}", answer_reply(cost=0.2)))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    assert await pool.relaunch("K-1", "high", "sonnet", None, [str(folder)]) == (
        f"Task K-1 starts again at effort high with sonnet and may change files inside "
        f"{folder}; its result comes back like a result."
    )
    events = await take(stream, 2)
    assert [event.status for event in events] == ["running", "done"]
    stored = await tasks.get("K-1")
    assert stored.writes == [str(folder)]
    opened = gateway.opens[1]
    assert opened["writes"] is True
    assert opened["write_roots"] == [folder]
    assert opened["resume"] == stored.session_id
    assert gateway.sessions[1].prompts == [f"[Jarvis] {prompt}"]


async def test_relaunch_of_a_queued_task_changes_it_in_place(
    config, tasks: TaskStore, gateway, bus, escalations
):
    single = config.model_copy(
        update={"workers": config.workers.model_copy(update={"max_concurrent": 1})}
    )
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, single)
    await pool.submit(request("K-1"))
    await pool.submit(request("K-2"))
    await until(lambda: worker.started == ["K-1"])
    assert await pool.relaunch("K-2", "high", "sonnet", None) == (
        "Task K-2 will run at effort high with sonnet."
    )
    stored = await tasks.get("K-2")
    assert (stored.effort, stored.model, stored.status) == ("high", "sonnet", "queued")
    worker.gates["K-1"].set()
    await until(lambda: "K-1" not in pool._active)
    await pool.close()


async def test_answer_uses_the_message_port_given_at_construction(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    assert "questions.message" not in inspect.getsource(WorkerPool.answer)
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)

    async def ask(data: dict):
        await worker.questions.ask("K-1", None, "Which edition?")

    gateway.script(
        "worker",
        echoed(BRIEF, [RunTool("think", ask, {"question": "Which edition?"}), *answer_reply()]),
        echoed(
            "[Jarvis] The answer to your question: The 2019 edition.",
            answer_reply(cost=0.2),
        ),
    )
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 2)
    await until(lambda: bool(worker.questions.open("K-1")))
    assert await pool.answer("K-1", "The 2019 edition.") is True
    events: list[WorkerEvent] = []
    async with asyncio.timeout(1.0):
        while not any(event.status == "done" for event in events):
            events.append(await anext(stream))
    [session] = gateway.sessions
    assert session.prompts[1] == "[Jarvis] The answer to your question: The 2019 edition."


async def test_two_messages_in_a_row_to_a_done_task_ride_one_round(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    second = json.dumps({**ANSWER, "speech": "The second page names two urns."})
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed("[Jarvis] First.", answer_reply(cost=0.2)),
        echoed("[Jarvis] Second.", reply(second, cost=0.3)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    dropped: list[str] = []
    sink = logger.add(lambda line: dropped.append(str(line)), level="WARNING", format="{message}")
    try:
        await pool.submit(request())
        events = await take(stream, 3)
        assert [e.status for e in events] == ["queued", "running", "done"]
        line = (
            "Sent to K-1; it reads it at its next step, and its reply comes with this "
            "round's result."
        )
        assert await pool.message("K-1", "First.") == (
            "Sent to K-1; its reply comes back like a result."
        )
        assert await pool.message("K-1", "Second.") == line
        events += await take(stream, 2)
        await until(lambda: "K-1" not in pool._active)
        await settle()
        assert [e.status for e in events] == ["queued", "running", "done", "running", "done"]
        assert [e.round for e in events] == [1, 1, 1, 2, 2]
        assert events[-1].speech == json.loads(second)["speech"]
        [session] = gateway.sessions
        assert session.prompts == [BRIEF, "[Jarvis] First.", "[Jarvis] Second."]
        assert not any("after its round ended" in line for line in dropped)
    finally:
        logger.remove(sink)


async def test_a_message_while_the_round_waits_for_a_slot_rides_that_round(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    single = config.model_copy(
        update={"workers": config.workers.model_copy(update={"max_concurrent": 1})}
    )
    gate = asyncio.Event()
    reached = asyncio.Event()

    async def hold(_data: dict):
        reached.set()
        await asyncio.wait_for(gate.wait(), GATE_S)

    second = json.dumps({**ANSWER, "speech": "The second page names two urns."})
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed("[Jarvis] First.", answer_reply(cost=0.2)),
        echoed("[Jarvis] Second.", reply(second, cost=0.3)),
    )
    gateway.script(
        "worker",
        echoed(
            BRIEF,
            [RunTool("Read", hold, {"file_path": "/notes/a.md"}), *answer_reply(cost=0.2)],
        ),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, single)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request("K-1"))
    await take(stream, 3)
    await pool.submit(request("K-2"))
    await asyncio.wait_for(reached.wait(), 1.0)
    line = (
        "Sent to K-1; it reads it at its next step, and its reply comes with this "
        "round's result."
    )
    assert await pool.message("K-1", "First.") == (
        "Sent to K-1; its reply comes back like a result."
    )
    assert await pool.message("K-1", "Second.") == line
    gate.set()
    async with asyncio.timeout(2.0):
        while len(gateway.sessions[0].prompts) < 3:
            await asyncio.sleep(0)
    [session] = gateway.sessions[:1]
    assert session.prompts == [BRIEF, "[Jarvis] First.", "[Jarvis] Second."]
    await pool.close()


async def test_a_message_after_the_result_starts_the_next_round(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    arrived = asyncio.Event()
    go = asyncio.Event()

    async def finish(record: WorkerTaskRecord) -> WorkerTaskRecord:
        if record.round == 2:
            arrived.set()
            await asyncio.wait_for(go.wait(), GATE_S)
        return record

    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed("[Jarvis] First.", answer_reply(cost=0.2)),
        echoed("[Jarvis] Second.", answer_reply(cost=0.3)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config, finish=finish)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    events = await take(stream, 3)
    assert [e.status for e in events] == ["queued", "running", "done"]
    assert await pool.message("K-1", "First.") == (
        "Sent to K-1; its reply comes back like a result."
    )
    events += await take(stream, 1)
    assert [(e.status, e.round) for e in events[3:]] == [("running", 2)]
    await asyncio.wait_for(arrived.wait(), 1.0)
    line = (
        "Sent to K-1; it reads it at its next step, and its reply comes with this "
        "round's result."
    )
    assert await pool.message("K-1", "Second.") == line
    go.set()
    events += await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    assert [e.status for e in events] == [
        "queued",
        "running",
        "done",
        "running",
        "done",
        "running",
        "done",
    ]
    assert [e.round for e in events] == [1, 1, 1, 2, 2, 3, 3]
    [session] = gateway.sessions
    assert session.prompts == [BRIEF, "[Jarvis] First.", "[Jarvis] Second."]


async def test_a_task_from_an_earlier_run_takes_two_messages(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    await tasks.upsert(
        running("K-1").model_copy(update={"status": "done", "finished_ts": 1_002.0})
    )
    gateway.script(
        "worker",
        echoed("[Jarvis] One more thing.", answer_reply(cost=0.1)),
        echoed("[Jarvis] And another.", answer_reply(cost=0.2)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    assert await pool.message("K-1", "One more thing.") == (
        "Sent to K-1; its reply comes back like a result."
    )
    line = (
        "Sent to K-1; it reads it at its next step, and its reply comes with this "
        "round's result."
    )
    assert await pool.message("K-1", "And another.") == line
    events = await take(stream, 2)
    await until(lambda: "K-1" not in pool._active)
    assert [e.status for e in events] == ["running", "done"]
    assert [e.round for e in events] == [2, 2]
    [opened] = gateway.opens
    assert opened["resume"] == "s-1"
    [session] = gateway.sessions
    assert session.prompts == ["[Jarvis] One more thing.", "[Jarvis] And another."]


def test_the_step_in_is_gone_from_src():
    assert importlib.util.find_spec("jarvis.app.step_in") is None
    assert importlib.util.find_spec("jarvis.workers.step_in") is None
    words = (
        "step_in",
        "StepIn",
        "stepped_in",
        "release_session",
        "reclaim_session",
        "claude --resume",
        "ctrl+left",
        "ctrl+right",
        "owner_session",
        "show_work",
        "_open_worker",
    )
    root = Path(jarvis.__file__).parent
    hits = [
        f"{path}: {word}"
        for path in root.rglob("*.py")
        for word in words
        if word in path.read_text(encoding="utf-8")
    ]
    assert hits == []
