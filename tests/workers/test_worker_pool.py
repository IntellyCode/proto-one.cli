import asyncio
import json
import time
from collections import defaultdict
from collections.abc import Collection
from pathlib import Path
from types import SimpleNamespace

import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import Evidence, TaskPort, WorkerEvent, WorkerNotice, WorkerTaskRecord
from jarvis.cores import CoreNames
from jarvis.memory.task_store import TaskStore
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.speech.cues import Cues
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
BRIEF = "Question: What does the wiki say about ambiguity aversion?"


class GatedWorker:
    """`TaskWorker` stand-in whose runs wait for a per-task gate and then answer."""

    def __init__(self):
        self.gates: defaultdict[str, asyncio.Event] = defaultdict(asyncio.Event)
        self.started: list[str] = []
        self.failing: set[str] = set()
        self.warmed: list[str] = []
        self.dropped: list[str] = []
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

    async def warm(self, record: WorkerTaskRecord):
        """Records the task whose session warms."""
        self.warmed.append(record.task_id)

    async def drop(self, task_id: str):
        """Records the dropped task."""
        self.dropped.append(task_id)

    def forget(self, task_id: str):
        """Does nothing."""


class UnopenedWorker(GatedWorker):
    """`GatedWorker` whose idle close reports no closed session, then ends the loop."""

    def __init__(self):
        super().__init__()
        self.calls = 0

    async def close_idle(
        self,
        now: float,
        held: set[str],
        showing: set[str],
        companions: Collection[str] = (),
    ) -> list[str]:
        """Reports no closed session once, then raises `CancelledError`."""
        self.calls += 1
        if self.calls > 1:
            raise asyncio.CancelledError
        return []


class PromptWorker(GatedWorker):
    """A `GatedWorker` that records the prompt of each run."""

    def __init__(self):
        super().__init__()
        self.prompts: list[str | None] = []

    async def run(
        self,
        record: WorkerTaskRecord,
        prompt: str | None = None,
        inbox: list[str] | None = None,
    ) -> WorkerTaskRecord:
        """Records the prompt, then behaves as `GatedWorker.run`."""
        self.prompts.append(prompt)
        return await super().run(record, prompt, inbox)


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


async def test_a_persistent_on_ask_round_ends_waiting_held(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(
        request().model_copy(update={"persistent": True, "deliver": "on_ask"})
    )
    await until(lambda: "K-1" not in pool._active)
    stored = await tasks.get("K-1")
    assert (stored.status, stored.held) == ("waiting", True)
    assert [record.task_id for record in await tasks.held()] == ["K-1"]
    await pool.close()


async def test_release_restarts_the_idle_clock_of_the_session(
    config, tasks: TaskStore, gateway, bus, escalations
):
    class SessionWorker(GatedWorker):
        """`GatedWorker` whose task carries a session recording its last activity."""

        def __init__(self):
            super().__init__()
            self.session_record = SimpleNamespace(last_activity=0.0)

        def session(self, task_id: str):
            """Returns the task's session record."""
            return self.session_record

    await tasks.upsert(
        running("K-1").model_copy(
            update={"status": "done", "finished_ts": 1_002.0, "held": True}
        )
    )
    worker = SessionWorker()
    pool = WorkerPool(
        worker,
        escalations,
        tasks,
        gateway,
        bus,
        config.workers,
        CoreNames(),
        clock=lambda: 5_000.0,
    )
    await pool.release("K-1")
    assert worker.session_record.last_activity == 5_000.0


async def test_cancel_drops_a_held_result_from_an_earlier_run(
    config, tasks: TaskStore, gateway, bus, escalations
):
    class ClosingWorker(GatedWorker):
        """`GatedWorker` that records every session it closes."""

        def __init__(self):
            super().__init__()
            self.closed: list[str] = []

        async def close(self, task_id: str):
            """Records the task and closes nothing."""
            self.closed.append(task_id)

    await tasks.upsert(
        running("K-1").model_copy(
            update={"status": "done", "finished_ts": 1_002.0, "held": True, "speech": "Done."}
        )
    )
    worker = ClosingWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    assert await pool.cancel("K-1") is True
    stored = await tasks.get("K-1")
    assert (stored.status, stored.held, stored.speech) == ("cancelled", False, "Done.")
    assert await tasks.held() == []
    assert worker.closed == ["K-1"]


async def test_a_held_result_is_readable_after_its_session_closed_and_a_follow_up_reopens_it(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    gateway.script("worker", echoed("[Lead] More.", answer_reply(cost=0.2)))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request().model_copy(update={"deliver": "on_ask"}))
    await until(lambda: pool._ledger["K-1"].status == "done" and pool._ledger["K-1"].held)
    assert (
        await worker.close_idle(
            time.time() + config.workers.held_close_s + 1, {"K-1"}, set()
        )
        == ["K-1"]
    )
    assert not worker.session("K-1").opened
    assert (await pool.get("K-1")).speech == ANSWER["speech"]
    other = pool_of(GatedWorker(), escalations, tasks, gateway, bus, config)
    assert (await other.get("K-1")).speech == ANSWER["speech"]
    await until(lambda: "K-1" not in pool._active)
    await pool.message("K-1", "More.")
    await until(lambda: len(gateway.opens) == 2)
    stored = await tasks.get("K-1")
    opened = gateway.opens[1]
    assert opened["resume"] == stored.session_id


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
    config = config.model_copy(
        update={"workers": config.workers.model_copy(update={"max_concurrent": 2})}
    )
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


async def test_a_finished_task_keeps_its_core_and_the_next_task_takes_a_new_one(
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
    await until(lambda: pool._ledger["K-1"].status == "done")
    assert cores.snapshot() == {"K-1": 1, "K-2": 2}
    third = await pool.submit(request("K-3"))
    assert third.core == "Core 3"
    await pool.close()


async def test_a_failed_and_a_cancelled_task_free_their_cores_for_the_next_tasks(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.failing.add("K-1")
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    first = await pool.submit(request("K-1"))
    second = await pool.submit(request("K-2"))
    assert (first.core, second.core) == ("Core 1", "Core 2")
    await until(lambda: len(worker.started) == 2)
    assert await pool.cancel("K-2")
    await until(lambda: pool._ledger["K-1"].status == "failed")
    assert (await pool.submit(request("K-3"))).core == "Core 1"
    assert (await pool.submit(request("K-4"))).core == "Core 2"
    await pool.close()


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
        echoed("[Lead] First note.", answer_reply(cost=0.2)),
        echoed("[Lead] Second note.", answer_reply(cost=0.3)),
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
    assert session.prompts == [BRIEF, "[Lead] First note.", "[Lead] Second note."]
    assert pool._active == {}
    assert pool.running() == []


async def test_a_message_after_done_starts_the_next_round_number_from_the_ledger(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed("[Lead] Second page.", answer_reply(cost=0.2)),
        echoed("[Lead] Third page.", answer_reply(cost=0.3)),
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


async def test_steer_sends_the_owners_words_and_tells_system_2(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    prompt = "[Lead] Maya writes to you directly: use the 2024 figures"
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


async def test_a_delivered_owner_message_plays_one_cue_and_x(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    prompt = "[Lead] Maya writes to you directly: use the 2024 figures"
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed(prompt, answer_reply(cost=0.2)),
    )
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    played: list[object] = []
    cue = Cues(Path("/System/Library/Sounds/Tink.aiff"), "derived", -6, bus, played.append)
    cue_task = asyncio.create_task(cue.run())
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    await pool.steer("K-1", "use the 2024 figures", "Maya")
    await take(stream, 2)
    await drain()
    assert len(played) == 1
    await pool.cancel("K-1")
    await pool.steer("K-1", "use the 2023 figures", "Maya")
    await drain()
    assert len(played) == 1
    cue_task.cancel()


async def test_a_round_jarvis_starts_after_an_owner_round_is_delivered_now(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    owner_prompt = "[Lead] Maya writes to you directly: use the 2024 figures"
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed(owner_prompt, answer_reply(cost=0.2)),
        echoed("[Lead] add the 2023 row", answer_reply(cost=0.3)),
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

    owner_prompt = "[Lead] Maya writes to you directly: use the 2024 figures"
    gateway.script(
        "worker",
        echoed(
            BRIEF,
            [RunTool("Read", hold_open, {"file_path": "/notes/a.md"}), *answer_reply(cost=0.1)],
        ),
        echoed(owner_prompt, answer_reply(cost=0.2)),
        echoed("[Lead] add the 2023 row", answer_reply(cost=0.3)),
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
    config = config.model_copy(
        update={"workers": config.workers.model_copy(update={"max_concurrent": 2})}
    )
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


async def test_steer_with_only_an_approval_question_sends_a_message(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request("K-1"))
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    await worker.questions.ask("K-1", "Core 1", "Yes?", action_id="A-7")
    assert await pool.steer("K-1", "use 2024", "Maya") == (
        "Sent to K-1; its reply comes back like a result."
    )
    assert [question.action_id for question in worker.questions.open("K-1")] == ["A-7"]
    await take(stream, 2)
    await pool.close()


async def test_a_question_in_an_owner_round_carries_by_owner(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)

    async def ask(data: dict):
        await worker.questions.ask("K-1", "Core 1", "Which year?")

    answer_prompt = "[Lead] The answer to your question: Maya writes to you directly: use 2024"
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

    answer_prompt = "[Lead] The answer to your question: Maya writes to you directly: use 2024"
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


async def test_a_reloaded_request_with_a_session_resumes_with_the_restart_line(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    await tasks.upsert(running("K-1"))
    gateway.script("worker", echoed(f"[Lead] {RESTART_PROMPT}", answer_reply()))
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
    assert session.prompts == [f"[Lead] {RESTART_PROMPT}"]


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


async def test_a_message_after_reload_finds_the_task_in_the_store(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    await tasks.upsert(
        running("K-1").model_copy(update={"status": "done", "finished_ts": 1_002.0})
    )
    gateway.script("worker", echoed("[Lead] One more thing.", answer_reply()))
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
    assert session.prompts == ["[Lead] One more thing."]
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
            "[Lead] The answer to your question: The 2019 edition.",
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
    assert session.prompts[1] == "[Lead] The answer to your question: The 2019 edition."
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


async def test_a_reload_keeps_the_round_number(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    await tasks.upsert(running("K-1"))
    gateway.script("worker", echoed(f"[Lead] {RESTART_PROMPT}", answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request("K-1").model_copy(update={"session_id": "s-1", "round": 3}))
    events = await take(stream, 3)
    assert [event.round for event in events] == [3, 3, 3]
    [opened] = gateway.opens
    assert opened["resume"] == "s-1"
    [session] = gateway.sessions
    assert session.prompts == [f"[Lead] {RESTART_PROMPT}"]


async def test_relaunch_resumes_at_the_new_effort_and_model(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script("worker", echoed(BRIEF, answer_reply(cost=0.1)))
    note = "The first answer was thin."
    prompt = RELAUNCH_PROMPT.format(effort="high", model="sonnet", writes="", note=f"{note} ")
    gateway.script("worker", echoed(f"[Lead] {prompt}", answer_reply(cost=0.2)))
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
    assert gateway.sessions[1].prompts == [f"[Lead] {prompt}"]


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
    gateway.script("worker", echoed(f"[Lead] {prompt}", answer_reply(cost=0.2)))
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
    assert gateway.sessions[1].prompts == [f"[Lead] {prompt}"]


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


async def test_a_relaunch_of_a_finished_task_calls_on_relaunch(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    gateway.script("worker", echoed(BRIEF, answer_reply(cost=0.1)))
    prompt = RELAUNCH_PROMPT.format(effort="high", model="sonnet", writes="", note="")
    gateway.script("worker", echoed(f"[Lead] {prompt}", answer_reply(cost=0.2)))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    stops: list[str] = []
    relaunches: list[str] = []
    pool = WorkerPool(
        worker,
        escalations,
        tasks,
        gateway,
        bus,
        config.workers,
        CoreNames(),
        on_stop=stops.append,
        on_relaunch=relaunches.append,
    )
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request())
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    await pool.relaunch("K-1", "high", "sonnet", None)
    assert (stops, relaunches) == ([], ["K-1"])
    await until(lambda: "K-1" not in pool._active)


async def test_two_messages_in_a_row_to_a_done_task_ride_one_round(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    second = json.dumps({**ANSWER, "speech": "The second page names two urns."})
    gateway.script(
        "worker",
        echoed(BRIEF, answer_reply(cost=0.1)),
        echoed("[Lead] First.", answer_reply(cost=0.2)),
        echoed("[Lead] Second.", reply(second, cost=0.3)),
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
        assert session.prompts == [BRIEF, "[Lead] First.", "[Lead] Second."]
        assert not any("after its round ended" in line for line in dropped)
    finally:
        logger.remove(sink)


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
        echoed("[Lead] First.", answer_reply(cost=0.2)),
        echoed("[Lead] Second.", answer_reply(cost=0.3)),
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
    assert session.prompts == [BRIEF, "[Lead] First.", "[Lead] Second."]


async def test_run_idle_close_ends_each_closed_task(
    config, tasks: TaskStore, gateway, bus, escalations
):
    class ClosingWorker(GatedWorker):
        """`GatedWorker` whose idle close reports one task and raises on the second tick."""

        def __init__(self):
            super().__init__()
            self.calls: list[tuple] = []

        async def close_idle(
            self,
            now: float,
            held: set[str],
            showing: set[str],
            companions: Collection[str] = (),
        ) -> list[str]:
            """Records its arguments, reports K-1 once, and raises on the next call."""
            self.calls.append((now, held, showing, set(companions)))
            if len(self.calls) > 1:
                raise asyncio.CancelledError
            return ["K-1"]

    ended: list[str] = []

    async def on_end(task_id: str):
        ended.append(task_id)

    async def tick(_: float):
        await asyncio.sleep(0)

    worker = ClosingWorker()
    pool = WorkerPool(
        worker,
        escalations,
        tasks,
        gateway,
        bus,
        config.workers,
        CoreNames(),
        on_end=on_end,
        showing=lambda: {"K-2"},
    )
    pool._sleep = tick
    with pytest.raises(asyncio.CancelledError):
        await pool.run_idle_close()
    assert ended == ["K-1"]
    assert worker.calls[0][2] == {"K-2"}


async def test_every_close_of_a_finished_tasks_session_publishes_one_quiet_done_event(
    config, tasks: TaskStore, gateway, bus, escalations
):
    class OpenWorker(GatedWorker):
        """`GatedWorker` with an idle session per task, open until closed."""

        def __init__(self):
            super().__init__()
            self.ticks = 0
            self.closed: set[str] = set()

        def session(self, task_id: str):
            """Returns the task's session without work in flight."""
            return SimpleNamespace(opened=task_id not in self.closed, busy=False)

        async def close(self, task_id: str):
            """Marks the task's session closed."""
            self.closed.add(task_id)

        async def close_idle(
            self,
            now: float,
            held: set[str],
            showing: set[str],
            companions: Collection[str] = (),
        ) -> list[str]:
            """Closes and reports K-1 once, and raises on the next call."""
            self.ticks += 1
            if self.ticks > 1:
                raise asyncio.CancelledError
            self.closed.add("K-1")
            return ["K-1"]

    async def tick(_: float):
        await asyncio.sleep(0)

    worker = OpenWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    pool._sleep = tick
    stream = aiter(bus.subscribe(WorkerEvent))
    for task_id in ("K-1", "K-2", "K-3"):
        await pool.submit(request(task_id))
        worker.gates[task_id].set()
        await take(stream, 3)
    with pytest.raises(asyncio.CancelledError):
        await pool.run_idle_close()
    assert await pool.cancel("K-2")
    await pool.close()
    events = await take(stream, 3)
    assert [(e.task_id, e.status, e.quiet, e.speech) for e in events] == [
        ("K-1", "done", True, None),
        ("K-2", "done", True, None),
        ("K-3", "done", True, None),
    ]
    assert (await tasks.get("K-1")).speech == "Done."


async def test_touch_starts_the_idle_clock_again(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy, tmp_path: Path
):
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, config.workers, tmp_path, policy, bus=bus)
    await worker.run(running("K-1"))
    await worker.run(running("K-2"))
    now = 5_000.0
    pool = WorkerPool(
        worker,
        escalations,
        tasks,
        gateway,
        bus,
        config.workers,
        CoreNames(),
        clock=lambda: now,
    )
    pool.touch("K-1")
    assert worker.session("K-1").last_activity == now
    assert await worker.close_idle(now + config.workers.idle_close_s - 1, set(), set()) == []
    assert worker.session("K-1").opened
    assert await worker.close_idle(now + config.workers.idle_close_s + 1, set(), set()) == [
        "K-1"
    ]
    pool.touch("K-2")
    assert (
        await worker.close_idle(now + config.workers.held_close_s - 1, {"K-2"}, set()) == []
    )
    assert await worker.close_idle(now + config.workers.held_close_s + 1, {"K-2"}, set()) == [
        "K-2"
    ]
    pool.touch("K-9")


async def test_cancel_ends_the_running_task(
    config, tasks: TaskStore, gateway, bus, escalations
):
    ended: list[str] = []

    async def on_end(task_id: str):
        ended.append(task_id)

    worker = GatedWorker()
    pool = WorkerPool(
        worker, escalations, tasks, gateway, bus, config.workers, CoreNames(), on_end=on_end
    )
    await pool.submit(request())
    await until(lambda: worker.started == ["K-1"])
    assert await pool.cancel("K-1")
    assert ended == ["K-1"]


async def test_a_quit_leaves_the_panels_to_the_next_sweep(
    config, tasks: TaskStore, gateway, bus, escalations
):
    ended: list[str] = []

    async def on_end(task_id: str):
        ended.append(task_id)

    worker = GatedWorker()
    pool = WorkerPool(
        worker, escalations, tasks, gateway, bus, config.workers, CoreNames(), on_end=on_end
    )
    await pool.submit(request())
    await until(lambda: worker.started == ["K-1"])
    await pool.close()
    assert ended == []


async def test_a_cancel_calls_on_stop(config, tasks: TaskStore, gateway, bus, escalations):
    stops: list[str] = []
    worker = GatedWorker()
    pool = WorkerPool(
        worker,
        escalations,
        tasks,
        gateway,
        bus,
        config.workers,
        CoreNames(),
        on_stop=stops.append,
    )
    await pool.submit(request())
    await until(lambda: worker.started == ["K-1"])
    assert await pool.cancel("K-1")
    assert stops == ["K-1"]


async def test_a_failed_round_calls_on_stop(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    stops: list[str] = []
    gateway.script("worker", echoed(BRIEF, [Fail(RuntimeError("boom"))]))
    worker = TaskWorker(gateway, context, config.workers, config.paths.wiki_dir, policy, bus=bus)
    pool = WorkerPool(
        worker,
        escalations,
        tasks,
        gateway,
        bus,
        config.workers,
        CoreNames(),
        on_stop=stops.append,
    )
    await pool.submit(request())
    await until(lambda: pool._ledger["K-1"].status == "failed")
    assert stops == ["K-1"]


async def test_note_appends_to_an_active_task_and_flushes(
    config, tasks: TaskStore, gateway, bus, escalations
):
    class FlushingWorker(GatedWorker):
        """`GatedWorker` that records every flush."""

        def __init__(self):
            super().__init__()
            self.flushed: list[str] = []

        async def flush(self, task_id: str):
            """Records the task."""
            self.flushed.append(task_id)

    worker = FlushingWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request())
    await until(lambda: worker.started == ["K-1"])
    await pool.note("K-1", "The joint moved.")
    assert pool._inbox["K-1"] == ["The joint moved."]
    assert worker.flushed == ["K-1"]
    await pool.cancel("K-1")


async def test_a_relaunched_cancelled_task_takes_a_message_before_its_round_starts(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request())
    assert await pool.cancel("K-1")
    round_before = pool._ledger["K-1"].round

    await pool.relaunch("K-1", "high", "sonnet", None)
    reply = await pool.message("K-1", "A-1 done: sent")
    record = pool._ledger["K-1"]
    worker.gates["K-1"].set()
    await until(lambda: "K-1" not in pool._active)

    assert reply == "Sent to K-1; it reads it when it starts."
    assert (record.status, record.round) == ("queued", round_before + 1)


async def test_a_second_relaunch_in_the_queued_window_merges_note_and_write_grant(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = PromptWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request())
    assert await pool.cancel("K-1")
    await pool.relaunch("K-1", "high", "sonnet", "first note")

    reply = await pool.relaunch("K-1", "low", None, "second note", ["/tmp/notes"])
    worker.gates["K-1"].set()
    await until(lambda: "K-1" not in pool._active)

    assert reply == "Task K-1 will run at effort low with sonnet."
    assert worker.prompts == [
        RELAUNCH_PROMPT.format(
            effort="low",
            model="sonnet",
            writes="You may now change files inside /tmp/notes. ",
            note="second note ",
        )
    ]


async def test_a_cancel_drops_the_pending_relaunch_ask(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = PromptWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request())
    assert await pool.cancel("K-1")
    await pool.relaunch("K-1", "high", "sonnet", "first note")

    assert await pool.cancel("K-1")

    assert pool._relaunch_asks == {}


async def test_a_persistent_round_ends_waiting_and_a_message_runs_the_next_round(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request().model_copy(update={"persistent": True}))
    events = await take(stream, 3)
    assert [e.status for e in events] == ["queued", "running", "waiting"]
    assert (await tasks.get("K-1")).status == "waiting"
    await until(lambda: "K-1" not in pool._active)
    assert await pool.message("K-1", "More.") == (
        "Sent to K-1; its reply comes back like a result."
    )
    events += await take(stream, 2)
    assert [e.status for e in events] == [
        "queued",
        "running",
        "waiting",
        "running",
        "waiting",
    ]
    assert [e.round for e in events] == [1, 1, 1, 2, 2]
    stored = await tasks.get("K-1")
    assert (stored.status, stored.round) == ("waiting", 2)
    assert (stored.speech, stored.detail) == ("Done.", "d")
    await pool.close()


async def test_an_opus_companion_runs_on_the_persistent_model(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    record = await pool.submit(
        request().model_copy(update={"persistent": True, "model": "opus"})
    )
    assert record.model == config.workers.persistent_model
    events = await take(stream, 3)
    assert [event.model for event in events] == [config.workers.persistent_model] * 3
    assert (await tasks.get("K-1")).model == config.workers.persistent_model
    await pool.close()


async def test_cancel_of_a_waiting_companion_stores_done_and_publishes_one_quiet_event(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    events = bus.subscribe(WorkerEvent)
    stream = aiter(events)
    await pool.submit(request().model_copy(update={"persistent": True}))
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    assert await pool.cancel("K-1") is True
    [ended] = await take(stream, 1)
    assert (ended.status, ended.quiet) == ("done", True)
    assert (ended.speech, ended.detail, ended.sources, ended.places) == (None, None, [], [])
    stored = await tasks.get("K-1")
    assert stored.status == "done"
    assert stored.finished_ts is not None
    assert (stored.speech, stored.detail) == ("Done.", "d")
    assert pool.companions() == []
    assert worker.dropped == ["K-1"]
    events.close()
    assert [event async for event in stream] == []


async def test_the_idle_tick_retires_a_closed_companion_quietly(
    config, tasks: TaskStore, gateway, bus, escalations
):
    class IdleWorker(GatedWorker):
        """`GatedWorker` whose idle close reports one companion, then ends the loop."""

        def __init__(self):
            super().__init__()
            self.calls: list[tuple] = []

        async def close_idle(
            self,
            now: float,
            held: set[str],
            showing: set[str],
            companions: Collection[str] = (),
        ) -> list[str]:
            """Records its arguments, reports K-1 once, and raises on the next call."""
            self.calls.append((now, held, showing, set(companions)))
            if len(self.calls) > 1:
                raise asyncio.CancelledError
            return ["K-1"]

    async def tick(_: float):
        await asyncio.sleep(0)

    worker = IdleWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request().model_copy(update={"persistent": True}))
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    pool._sleep = tick
    with pytest.raises(asyncio.CancelledError):
        await pool.run_idle_close()
    assert worker.calls[0][3] == {"K-1"}
    [ended] = await take(stream, 1)
    assert (ended.status, ended.quiet) == ("done", True)
    stored = await tasks.get("K-1")
    assert (stored.status, stored.speech) == ("done", "Done.")
    assert worker.dropped == ["K-1"]


async def test_a_companion_with_never_stays_waiting_across_the_idle_tick(
    config, context, tasks: TaskStore, gateway, bus, escalations, policy
):
    workers = config.workers.model_copy(update={"persistent_idle_s": "never"})
    single = config.model_copy(update={"workers": workers})
    gateway.script("worker", echoed(BRIEF, answer_reply()))
    worker = TaskWorker(gateway, context, workers, config.paths.wiki_dir, policy, bus=bus)
    pool = pool_of(worker, escalations, tasks, gateway, bus, single)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request().model_copy(update={"persistent": True}))
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)

    calls = 0

    async def tick(_: float):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise asyncio.CancelledError
        await asyncio.sleep(0)

    pool._sleep = tick
    with pytest.raises(asyncio.CancelledError):
        await pool.run_idle_close()
    stored = await tasks.get("K-1")
    assert stored.status == "waiting"
    assert worker.session("K-1").opened


async def test_cancel_of_a_running_companion_drops_its_handover(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    await pool.submit(request().model_copy(update={"persistent": True}))
    await until(lambda: worker.started == ["K-1"])
    assert await pool.cancel("K-1") is True
    assert worker.dropped == ["K-1"]
    assert (await tasks.get("K-1")).status == "cancelled"


async def test_the_idle_tick_retires_a_companion_whose_session_never_opened(
    config, tasks: TaskStore, gateway, bus, escalations
):
    async def tick(_: float):
        await asyncio.sleep(0)

    worker = UnopenedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request().model_copy(update={"persistent": True}))
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    pool._clock = lambda: time.time() + config.workers.persistent_idle_s + 1
    pool._sleep = tick
    with pytest.raises(asyncio.CancelledError):
        await pool.run_idle_close()
    [ended] = await take(stream, 1)
    assert (ended.status, ended.quiet) == ("done", True)
    assert (await tasks.get("K-1")).status == "done"
    assert pool.companions() == []
    assert worker.dropped == ["K-1"]


async def test_a_companion_whose_session_never_opened_stays_with_never(
    config, tasks: TaskStore, gateway, bus, escalations
):
    async def tick(_: float):
        await asyncio.sleep(0)

    workers = config.workers.model_copy(update={"persistent_idle_s": "never"})
    single = config.model_copy(update={"workers": workers})
    worker = UnopenedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, single)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request().model_copy(update={"persistent": True}))
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    pool._clock = lambda: time.time() + 10_000.0
    pool._sleep = tick
    with pytest.raises(asyncio.CancelledError):
        await pool.run_idle_close()
    assert (await tasks.get("K-1")).status == "waiting"
    assert [record.task_id for record in pool.companions()] == ["K-1"]
    assert worker.dropped == []


async def test_close_keeps_companions_for_a_reload_and_ends_them_on_a_shutdown(
    config, tasks: TaskStore, gateway, bus, escalations
):
    worker = GatedWorker()
    worker.gates["K-1"].set()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.submit(request().model_copy(update={"persistent": True}))
    await take(stream, 3)
    await until(lambda: "K-1" not in pool._active)
    await pool.close(end=False)
    assert (await tasks.get("K-1")).status == "waiting"
    assert worker.dropped == []
    await pool.close(end=True)
    stored = await tasks.get("K-1")
    assert stored.status == "done"
    assert worker.dropped == ["K-1"]
    [ended] = await take(stream, 1)
    assert (ended.status, ended.quiet) == ("done", True)


async def test_adopt_keeps_a_stored_companion_and_warms_it(
    config, tasks: TaskStore, gateway, bus, escalations
):
    await tasks.upsert(
        running("K-1").model_copy(update={"status": "waiting", "persistent": True})
    )
    worker = GatedWorker()
    pool = pool_of(worker, escalations, tasks, gateway, bus, config)
    stream = aiter(bus.subscribe(WorkerEvent))
    await pool.adopt("K-1")
    [adopted] = await take(stream, 1)
    assert (adopted.status, adopted.quiet, adopted.core) == ("waiting", True, "Core 1")
    assert pool._ledger["K-1"].core == "Core 1"
    await until(lambda: worker.warmed == ["K-1"])
    assert [record.task_id for record in pool.companions()] == ["K-1"]


