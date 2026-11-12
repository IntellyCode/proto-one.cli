import asyncio
import time

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.config.workers_config import WorkersConfig
from jarvis.contracts.events.worker_event import WorkerEvent
from jarvis.contracts.records.task_request import TaskRequest
from jarvis.contracts.records.worker_task_record import WorkerTaskRecord
from jarvis.cores import CoreNames
from jarvis.memory.task_store import TaskStore
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult
from jarvis.workers.escalation_runner import EscalationRunner
from jarvis.workers.task_worker import TaskWorker

ACTIVE = ("queued", "running")


class WorkerPool:
    """Runs background tasks, at most `max_concurrent` at a time, and Opus escalations.

    Implements `TaskPort`. Each task runs as its own asyncio task; tasks beyond the limit wait
    queued in submission order. Every status change of a task is stored in `worker_tasks` and
    published as a `WorkerEvent`, with priority 3 for a finished answer and 2 for every other
    status; the
    event and the record carry `started_by`, the self the result belongs to. `running()` holds
    the queued and running records of both selves and `all()` the latest record of every accepted
    task, ended ones included. An
    accepted task takes a core name from `cores` that its record and events carry, and a task
    that ends returns the number.
    Escalations are stored in `worker_tasks` with kind `research` and the origin in `detail`.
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
    ):
        self._cores = cores
        self._worker = worker
        self._escalations = escalations
        self._tasks = tasks
        self._gateway = gateway
        self._bus = bus
        self._slots = asyncio.Semaphore(config.max_concurrent)
        self._records: dict[str, WorkerTaskRecord] = {}
        self._ledger: dict[str, WorkerTaskRecord] = {}
        self._runs: dict[str, asyncio.Task] = {}

    async def submit(self, request: TaskRequest) -> WorkerTaskRecord:
        """Queues `request` and returns its task record.

        A task submitted while usage is spent yields a failed record with the error
        `usage paused`. A worker role at its daily cap yields a failed record with the error
        `daily worker budget reached`.
        """
        record = WorkerTaskRecord(
            **request.model_dump(),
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
        self._runs[record.task_id] = asyncio.create_task(self._run(record))
        return record

    def running(self) -> list[WorkerTaskRecord]:
        """Returns the records of queued and running tasks, oldest first."""
        return list(self._records.values())

    def all(self) -> list[WorkerTaskRecord]:
        """Returns the latest record of every task accepted this run, oldest first."""
        return list(self._ledger.values())

    async def cancel(self, task_id: str) -> bool:
        """Cancels the task, interrupting its session when it runs.

        Returns:
            Whether the task was queued or running.
        """
        run = self._runs.get(task_id)
        if run is None:
            return False
        if self._records[task_id].status == "running":
            await self._worker.interrupt(task_id)
        run.cancel()
        await asyncio.wait([run])
        return True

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
        """Cancels every queued and running task."""
        for task_id in list(self._runs):
            await self.cancel(task_id)

    async def _run(self, record: WorkerTaskRecord):
        try:
            async with self._slots:
                record = await self._change(record, status="running", started_ts=time.time())
                record = await self._worker.run(record)
                await self._change(record, status="done", finished_ts=time.time())
        except asyncio.CancelledError:
            await self._change(record, status="cancelled", finished_ts=time.time())
            raise
        except UsagePausedError:
            logger.info("Task {} failed: usage paused", record.task_id)
            await self._change(
                record, status="failed", finished_ts=time.time(), error="usage paused"
            )
        except Exception as error:
            logger.exception("Task {} failed", record.task_id)
            await self._change(
                record, status="failed", finished_ts=time.time(), error=_line(error)
            )
        finally:
            del self._runs[record.task_id]
            self._cores.free(record.task_id)

    async def _change(self, record: WorkerTaskRecord, **update) -> WorkerTaskRecord:
        record = record.model_copy(update=update)
        await self._tasks.upsert(record)
        self._ledger[record.task_id] = record
        if record.status in ACTIVE:
            self._records[record.task_id] = record
        else:
            del self._records[record.task_id]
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
            )
        )
        return record


def _line(error: Exception) -> str:
    return f"{type(error).__name__}: {error}".splitlines()[0]
