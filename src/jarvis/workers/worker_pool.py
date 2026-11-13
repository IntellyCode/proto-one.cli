import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.config.workers_config import WorkersConfig
from jarvis.contracts import (
    Effort,
    TaskRequest,
    WorkerEvent,
    WorkerModel,
    WorkerNotice,
    WorkerTaskRecord,
)
from jarvis.cores import CoreNames
from jarvis.memory.task_store import TaskStore
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult
from jarvis.workers.escalation_runner import EscalationRunner
from jarvis.workers.evidence_check import EvidenceCheck
from jarvis.workers.step_in import StepIn
from jarvis.workers.task_worker import RESTART_PROMPT, TaskWorker
from jarvis.workers.worker_questions import WorkerQuestions
from jarvis.workers.worker_session import WorkerSession

ACTIVE = ("queued", "running")
IDLE_TICK_S = 30.0
RELAUNCH_PROMPT = (
    "Jarvis starts this task again at effort {effort} with model {model}. {note}Continue "
    "the task and finish with the whole answer in the output form."
)


class WorkerPool:
    """Runs background tasks, at most `max_concurrent` at a time, and Opus escalations.

    Implements `TaskPort`. Each task runs one round at a time as its own asyncio task; tasks
    beyond the limit wait queued in submission order. Every status change of a task is stored
    in `worker_tasks` and published as a `WorkerEvent`, with priority 3 for a finished answer
    and 2 for every other status; the event and the record carry `started_by`, the self the
    result belongs to. `message` sends a message into the task's live round, puts it in the
    inbox a queued task's first round sends, and starts a new round of a finished one; a
    message that waits while a round ends starts the next round. A round that ends with a
    question open stays running until `answer` sends the task its answer, and the task keeps
    its core until the round that finishes it. A new round numbers itself from the ledger's
    record, and a restored task keeps its round. `relaunch` starts a task again at a new effort
    or model, resuming its session, and `get` reads a record from this run or an earlier one.
    `run_idle_close` closes worker sessions that have gone idle. Each round's quotes are
    checked against the task's folder, and the note and misses are stored with the result. A
    result with `deliver == "on_ask"` is stored held; `release` marks it delivered. `running()`
    holds the queued and running records of both selves and `all()` the latest record of every
    accepted task, ended ones included. An accepted task takes a core name from `cores` that
    its record and events carry, and a task that ends returns the number. Escalations are
    stored in `worker_tasks` with kind `research` and the origin in `detail`. `release_session`
    waits out the task's work and hands its session to the owner's `claude --resume`;
    `reclaim_session` takes it back and tells System 2. A message that arrives during a
    step-in waits for the reclaim. `finish` runs on each record after the evidence check and
    before the `done` change.
    """

    def __init__(
        self,
        worker: TaskWorker,
        escalations: EscalationRunner,
        tasks: TaskStore,
        gateway: ClaudeGateway,
        bus: EventBus,
        config: WorkersConfig,
        cores: CoreNames,
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        root: Path | None = None,
        finish: Callable[[WorkerTaskRecord], Awaitable[WorkerTaskRecord]] | None = None,
    ):
        self._cores = cores
        self._worker = worker
        self._escalations = escalations
        self._tasks = tasks
        self._gateway = gateway
        self._bus = bus
        self._clock = clock
        self._sleep = sleep
        self._root = root
        self._finish = finish
        self._stepped: dict[str, str] = {}
        self._evidence = EvidenceCheck()
        self._slots = asyncio.Semaphore(config.max_concurrent)
        self._records: dict[str, WorkerTaskRecord] = {}
        self._ledger: dict[str, WorkerTaskRecord] = {}
        self._active: dict[str, asyncio.Task] = {}
        self._inbox: dict[str, list[str]] = {}
        self._restored: set[str] = set()
        self._relaunching: set[str] = set()
        if worker is not None:
            worker.bind(WorkerQuestions(worker.session, bus, self.message, clock=clock))

    async def submit(self, request: TaskRequest) -> WorkerTaskRecord:
        """Queues `request` and returns its task record.

        A task submitted while usage is spent yields a failed record with the error
        `usage paused`. A worker role at its daily cap yields a failed record with the error
        `daily worker budget reached`.
        """
        record = WorkerTaskRecord(
            **request.model_dump(exclude={"session_id"}),
            session_id=request.session_id or str(uuid.uuid4()),
            status="queued",
            started_ts=None,
            finished_ts=None,
            speech=None,
            detail=None,
            sources=[],
            cost_usd=None,
            error=None,
            injected_ids=[],
        )
        previous = await self._tasks.get(request.task_id)
        if (
            previous is not None
            and previous.started_ts is not None
            and request.session_id is not None
        ):
            self._restored.add(record.task_id)
        if not self._gateway.available:
            logger.info("Refused task {}: usage paused", request.task_id)
            self._cores.free(request.task_id)
            return record.model_copy(update={"status": "failed", "error": "usage paused"})
        if not await self._gateway.allows("worker"):
            logger.info("Refused task {}: daily worker budget reached", request.task_id)
            self._cores.free(request.task_id)
            return record.model_copy(
                update={"status": "failed", "error": "daily worker budget reached"}
            )
        core = self._cores.assign(request.task_id)
        logger.info("Task {} is {}", request.task_id, core)
        record = await self._change(record.model_copy(update={"core": core}))
        self._active[record.task_id] = asyncio.create_task(self._execute(record.task_id, None))
        return record

    def running(self) -> list[WorkerTaskRecord]:
        """Returns the records of queued and running tasks, oldest first."""
        return list(self._records.values())

    def all(self) -> list[WorkerTaskRecord]:
        """Returns the latest record of every task accepted this run, oldest first."""
        return list(self._ledger.values())

    async def message(self, task_id: str, text: str) -> str:
        """Sends `text` to the task and returns the line the caller reads."""
        record = self._ledger.get(task_id)
        if record is None:
            record = await self._tasks.get(task_id)
            if record is None:
                return f"Task {task_id} is unknown."
            record = record.model_copy(
                update={"session_id": record.session_id or await self._tasks.session(task_id)}
            )
            self._ledger[task_id] = record
        session = self._worker.session(task_id)
        if session is not None and session.stepped_in:
            self._stepped[task_id] = text
            return f"Sent to {task_id}; it reads it when the owner leaves its session."
        if record.status in ("cancelled", "failed"):
            return f"Task {task_id} has {record.status}; relaunch it or start a new task."
        if record.status == "queued":
            self._inbox.setdefault(task_id, []).append(text)
            return f"Sent to {task_id}; it reads it when it starts."
        if task_id in self._active:
            self._inbox.setdefault(task_id, []).append(text)
            await self._worker.flush(task_id)
            return (
                f"Sent to {task_id}; it reads it at its next step, and its reply comes with "
                "this round's result."
            )
        self._active[task_id] = asyncio.create_task(self._execute(task_id, text))
        return f"Sent to {task_id}; its reply comes back like a result."

    async def answer(self, task_id: str, answer: str) -> bool:
        """Answers the task's oldest open question; returns whether one was open."""
        return await self._worker.questions.answer(task_id, answer)

    async def cancel(self, task_id: str) -> bool:
        """Cancels the task, interrupting its session when it runs, or closes its idle session.

        Returns:
            Whether the task was queued or running, or a finished task's open session closed.
        """
        self._inbox.pop(task_id, None)
        record = self._ledger.get(task_id)
        active = self._active.pop(task_id, None)
        if active is not None:
            await self._worker.interrupt(task_id)
            active.cancel()
            await asyncio.wait([active])
            record = self._ledger.get(task_id)
            await self._worker.close(task_id)
            if record is not None and record.status in ACTIVE:
                self._cores.free(task_id)
                await self._change(record, status="cancelled", finished_ts=time.time())
            return True
        if record is not None and record.status in ACTIVE:
            await self._worker.close(task_id)
            self._cores.free(task_id)
            await self._change(record, status="cancelled", finished_ts=time.time())
            return True
        session = self._worker.session(task_id)
        if (
            record is not None
            and record.status == "done"
            and session is not None
            and session.opened
            and not session.busy
        ):
            await self._worker.close(task_id)
            return True
        return False

    async def release(self, task_id: str):
        """Marks the held result of `task_id` as delivered."""
        record = self._ledger.get(task_id)
        if record is None:
            record = await self._tasks.get(task_id)
            if record is None:
                return
            self._ledger[task_id] = record
        if not record.held:
            return
        record = record.model_copy(update={"held": False})
        await self._tasks.upsert(record)
        self._ledger[task_id] = record

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Returns the task's latest record, from this run or an earlier one."""
        record = self._ledger.get(task_id)
        if record is not None:
            return record
        return await self._tasks.get(task_id)

    async def relaunch(
        self,
        task_id: str,
        effort: Effort | None = None,
        model: WorkerModel | None = None,
        note: str | None = None,
    ) -> str:
        """Starts the task again at a new effort or model and returns the line the caller reads."""
        self._inbox.pop(task_id, None)
        record = self._ledger.get(task_id)
        if record is None:
            record = await self._tasks.get(task_id)
            if record is None:
                return f"Task {task_id} is unknown."
            self._ledger[task_id] = record
        effort = record.effort if effort is None else effort
        model = record.model if model is None else model
        label = model or "the worker role's model"
        if record.status == "queued":
            stored = record.model_copy(update={"effort": effort, "model": model})
            await self._tasks.upsert(stored)
            self._ledger[task_id] = stored
            return f"Task {task_id} will run at effort {effort} with {label}."
        active = self._active.pop(task_id, None)
        if active is not None:
            self._relaunching.add(task_id)
            await self._worker.interrupt(task_id)
            active.cancel()
            await asyncio.wait([active])
            self._relaunching.discard(task_id)
        await self._worker.close(task_id)
        self._worker.forget(task_id)
        stored = record.model_copy(update={"effort": effort, "model": model})
        await self._tasks.upsert(stored)
        self._ledger[task_id] = stored
        prompt = RELAUNCH_PROMPT.format(
            effort=effort, model=label, note=f"{note} " if note else ""
        )
        self._active[task_id] = asyncio.create_task(self._execute(task_id, prompt))
        return (
            f"Task {task_id} starts again at effort {effort} with {label}; its result comes "
            "back like a result."
        )

    def session(self, task_id: str) -> WorkerSession | None:
        """Returns the task's session, or None when the task has none."""
        return self._worker.session(task_id)

    async def release_session(self, task_id: str) -> StepIn:
        """Releases the task's session to the owner's `claude --resume` and returns its details.

        Waits until no query runs and no question waits, closes the client and marks the
        session stepped in.

        Raises:
            KeyError: When the task has no session id or no session.
        """
        record = self._ledger.get(task_id)
        session = self._worker.session(task_id)
        if record is None or record.session_id is None or session is None:
            raise KeyError(task_id)
        await session.wait_free()
        await session.close()
        session.stepped_in = True
        options = session.options
        return StepIn(
            task_id=task_id,
            session_id=session.session_id,
            cwd=options.cwd,
            settings=options.settings,
            core=record.core,
            tools=list(options.tools),
            allowed=session.allowed,
            add_dirs=list(options.write_roots),
            trusted=options.trusted,
            mode=session.mode,
        )

    async def reclaim_session(self, task_id: str):
        """Takes the task's session back after the owner's turns and queues what arrived.

        Clears the stepped-in mark, publishes the owner-session notice and sends a message that
        waited during the step-in. The session stays closed; the next round reopens it with
        `resume`.
        """
        session = self._worker.session(task_id)
        if session is None:
            return
        session.stepped_in = False
        record = self._ledger.get(task_id)
        core = record.core if record is not None else self._worker.core(task_id)
        self._bus.publish(
            WorkerNotice(
                ts=time.time(),
                task_id=task_id,
                core=core,
                kind="owner_session",
                text=f"the owner worked in {core}'s session",
            )
        )
        queued = self._stepped.pop(task_id, None)
        if queued is not None:
            await self.message(task_id, queued)

    async def run_idle_close(self):
        """Closes the idle worker sessions on a fixed tick, forever."""
        while True:
            await self._sleep(IDLE_TICK_S)
            await self._worker.close_idle(self._clock())

    async def escalate(self, request: EscalationRequest) -> EscalationResult:
        """Answers one escalation and stores it as a `research` task.

        An escalation whose stored task is `done` returns the stored answer and cost without a
        Claude call. A cancelled escalation stores the status `cancelled` and re-raises.

        Raises:
            RuntimeError: When the escalation role is at its daily cap.
        """
        now = time.time()
        record = WorkerTaskRecord(
            task_id=request.escalation_id,
            conversation_id=None,
            origin_turn_id=None,
            question=request.question,
            kind="research",
            effort=request.effort,
            created_ts=now,
            started_by="quick",
            status="running",
            started_ts=now,
            finished_ts=None,
            speech=None,
            detail=f"Escalated by {request.origin_role} job {request.origin_job_id}.",
            sources=[],
            cost_usd=None,
            error=None,
            injected_ids=[],
        )
        stored = await self._tasks.get(request.escalation_id)
        if stored is not None and stored.status == "done":
            logger.info("Escalation {} answered from its stored task", request.escalation_id)
            return EscalationResult(
                escalation_id=request.escalation_id,
                answer=stored.detail.removeprefix(f"{record.detail}\n\n"),
                cost_usd=stored.cost_usd,
            )
        if not self._gateway.available:
            error = "usage paused"
            await self._tasks.upsert(
                record.model_copy(
                    update={"status": "failed", "finished_ts": time.time(), "error": error}
                )
            )
            raise RuntimeError(error)
        if not await self._gateway.allows("escalation"):
            error = "daily escalation budget reached"
            await self._tasks.upsert(
                record.model_copy(
                    update={"status": "failed", "finished_ts": time.time(), "error": error}
                )
            )
            raise RuntimeError(error)
        await self._tasks.upsert(record)
        try:
            result = await self._escalations.run(request)
        except asyncio.CancelledError:
            await self._tasks.upsert(
                record.model_copy(update={"status": "cancelled", "finished_ts": time.time()})
            )
            raise
        except Exception as error:
            await self._tasks.upsert(
                record.model_copy(
                    update={"status": "failed", "finished_ts": time.time(), "error": _line(error)}
                )
            )
            raise
        await self._tasks.upsert(
            record.model_copy(
                update={
                    "status": "done",
                    "finished_ts": time.time(),
                    "detail": f"{record.detail}\n\n{result.answer}",
                    "cost_usd": result.cost_usd,
                }
            )
        )
        return result

    async def close(self):
        """Cancels every queued and running task and closes every open session."""
        for record in list(self._ledger.values()):
            if record.status in ACTIVE:
                await self.cancel(record.task_id)
        for task_id in list(self._ledger):
            await self._worker.close(task_id)

    async def _execute(self, task_id: str, prompt: str | None):
        """Runs one round of the task: the brief, a message, the restart line or a relaunch."""
        record = self._ledger[task_id]
        try:
            async with self._slots:
                record = self._ledger[task_id]
                restored = task_id in self._restored
                self._restored.discard(task_id)
                keep_round = record.status == "queued" or restored
                round_number = record.round if keep_round else record.round + 1
                core = record.core
                if record.status != "running":
                    core = self._cores.assign(task_id)
                record = await self._change(
                    record,
                    status="running",
                    round=round_number,
                    core=core,
                    started_ts=record.started_ts or time.time(),
                    finished_ts=None,
                )
                if prompt is None and restored:
                    prompt = RESTART_PROMPT
                record = await self._worker.run(
                    record, prompt, self._inbox.setdefault(task_id, [])
                )
                record = await self._with_evidence(record)
                record = await self._with_finish(record)
                if self._worker.questions.open(task_id):
                    logger.info("Task {} waits on an answer", task_id)
                    await self._change(record, status="running")
                else:
                    await self._change(record, status="done", finished_ts=time.time())
                    self._cores.free(task_id)
        except asyncio.CancelledError:
            if task_id not in self._relaunching:
                await self._change(record, status="cancelled", finished_ts=time.time())
                self._cores.free(task_id)
            raise
        except UsagePausedError:
            logger.info("Task {} failed: usage paused", task_id)
            await self._change(
                record, status="failed", finished_ts=time.time(), error="usage paused"
            )
            self._cores.free(task_id)
        except Exception as error:
            logger.exception("Task {} failed", task_id)
            await self._change(
                record, status="failed", finished_ts=time.time(), error=_line(error)
            )
            self._cores.free(task_id)
        finally:
            if self._active.get(task_id) is asyncio.current_task():
                del self._active[task_id]
                record = self._ledger.get(task_id)
                inbox = self._inbox.get(task_id)
                if record is not None and record.status in ("done", "running") and inbox:
                    text = inbox.pop(0)
                    self._active[task_id] = asyncio.create_task(self._execute(task_id, text))
                elif record is not None and record.status in ("cancelled", "failed"):
                    for _ in self._inbox.pop(task_id, []):
                        logger.info(
                            "Task {} dropped a message after it {}", task_id, record.status
                        )

    async def _with_evidence(self, record: WorkerTaskRecord) -> WorkerTaskRecord:
        """Returns `record` carrying the check of its quotes against the task's folder."""
        if not record.evidence:
            return record
        folder = Path(record.cwd) if record.cwd else self._root
        note, misses = await self._evidence.check(record.evidence, folder)
        return record.model_copy(update={"evidence_note": note, "evidence_misses": misses})

    async def _with_finish(self, record: WorkerTaskRecord) -> WorkerTaskRecord:
        """Returns `record` after the finish hook has run on it."""
        if self._finish is None:
            return record
        return await self._finish(record)

    async def _change(self, record: WorkerTaskRecord, **update) -> WorkerTaskRecord:
        record = record.model_copy(update=update)
        if record.status == "done" and record.deliver == "on_ask" and "held" not in update:
            record = record.model_copy(update={"held": True})
        await self._tasks.upsert(record)
        self._ledger[record.task_id] = record
        if record.status in ACTIVE:
            self._records[record.task_id] = record
        else:
            self._records.pop(record.task_id, None)
        logger.info("Task {} {}", record.task_id, record.status)
        self._bus.publish(
            WorkerEvent(
                ts=time.time(),
                task_id=record.task_id,
                conversation_id=record.conversation_id,
                origin_turn_id=record.origin_turn_id,
                kind=record.kind,
                status=record.status,
                effort=record.effort,
                summary=f"{record.status}: {' '.join(record.question.split())}",
                speech=record.speech,
                detail=record.detail,
                sources=record.sources,
                priority=3 if record.status == "done" else 2,
                cost_usd=record.cost_usd,
                error=record.error,
                core=record.core,
                started_by=record.started_by,
                round=record.round,
                deliver=record.deliver,
                evidence_note=record.evidence_note,
                evidence_misses=record.evidence_misses,
                places=record.places,
            )
        )
        return record


def _line(error: Exception) -> str:
    return f"{type(error).__name__}: {error}".splitlines()[0]
