import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.config.workers_config import WorkersConfig
from jarvis.contracts import (
    Effort,
    TaskMessageSender,
    TaskRequest,
    WorkerEvent,
    WorkerModel,
    WorkerNotice,
    WorkerTaskRecord,
)
from jarvis.contracts.literals import TERMINAL_STATUSES
from jarvis.cores import CoreNames
from jarvis.memory.task_message_log import TaskMessageLog
from jarvis.memory.task_store import TaskStore
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.workers.escalation_request import EscalationRequest
from jarvis.workers.escalation_result import EscalationResult
from jarvis.workers.escalation_runner import EscalationRunner
from jarvis.workers.evidence_check import EvidenceCheck
from jarvis.workers.task_worker import RESTART_PROMPT, TaskWorker
from jarvis.workers.worker_questions import WorkerQuestions

ACTIVE = ("queued", "running")
IDLE_TICK_S = 30.0
RELAUNCH_PROMPT = (
    "The task starts again at effort {effort} with model {model}. {writes}{note}Continue "
    "the task and finish with the whole answer in the output form."
)


class WorkerPool:
    """Runs background tasks, at most `max_concurrent` at a time, and Opus escalations.

    Implements `TaskPort`. Each task runs one round at a time as its own asyncio task; tasks
    beyond the limit wait queued in submission order. Every status change of a task is stored
    in `worker_tasks` and published as a `WorkerEvent`, with priority 3 for a finished answer
    and 2 for every other status; the event and the record carry `started_by`, the self the
    result belongs to, and each event names the task's model, or `default_model` when the task
    names none. `message` sends a message into the task's live round, puts it in the
    inbox a queued task's first round sends, and starts a new round of a finished one; a
    message that waits while a round ends starts the next round. A round that ends with a
    question open stays running until `answer` sends the task its answer, and the task keeps
    its core for the run. A new round numbers itself from the ledger's
    record, and a restored task keeps its round. `relaunch` starts a task again at a new effort
    or model, resuming its session, and with new write folders; `get` reads a record from this
    run or an earlier one.
    `run_idle_close` closes worker sessions that have gone idle: the session of a held `on_ask`
    result after `held_close_s` from the result, every other session after `idle_close_s`; the
    result itself stays in the task store. Every close of a finished task's session, by the
    idle close, a cancel or the shutdown, publishes one quiet `done` event, and a dropped held
    result publishes one quiet `cancelled` event; the work pane drops the task's row on both.
    Each
    round's quotes are checked against the task's folder, and the note and misses are stored
    with the result. A result with `deliver == "on_ask"` is stored held; `release` marks it
    delivered. `running()` holds the queued and running records of both selves and `all()` the
    latest record of every accepted task, ended ones included. An accepted task takes a core
    name from `cores` that its record and events carry and keeps it for the run; a refused task
    returns its number. Escalations are stored in `worker_tasks` like every task, with the
    origin in `detail`. `finish` runs on each record after the evidence check and before the
    `done` change. `steer` sends the owner's words from the worker view through `message`, or
    as the answer to the task's open question, tells System 2, and marks the task's running or
    next round as the owner's: that round's end is stored held and published with `by_owner`,
    its questions carry `by_owner`, and the mark clears when the round ends. `on_stop` runs with
    the task id when a record becomes `cancelled` or `failed` and on every cancel of a known
    task. `on_relaunch` runs with the task id on a relaunch of a started task, before its new
    round starts. A relaunched task reads `queued` until its new round starts. A relaunch of a
    task that reads `queued` merges its note and write grant into the round that waits. `on_end`
    runs when a task's session ends. The idle close keeps
    open the sessions of the tasks `showing` returns, and `touch` starts a task's idle clock
    again. `note` puts a line in a task's inbox; a running round reads it at its next step and
    a later round with its first query. With `messages`, the messages a known, live task
    receives from the owner or System 1 are logged in arrival order: his typed words, and
    System 1's messages, answers and relaunch notes.

    A record with `persistent` is a companion: each round ends `waiting`, its session stays
    open, and it lives until `cancel` ends it, `persistent_idle_s` passes without a message, or
    the full shutdown. `companions` lists the living companions oldest first. `adopt` brings a
    stored companion into this run, gives it a core and warms its session. An end stores the
    record `done` with `finished_ts` and publishes one quiet event; the event carries the status
    change with speech, detail, sources and places empty, and the stored record keeps its
    result. `close(end=False)` keeps the companions for a reload, and `close(end=True)` ends
    them.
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
        default_model: str | None = None,
        on_end: Callable[[str], Awaitable[Any]] | None = None,
        showing: Callable[[], set[str]] = set,
        messages: TaskMessageLog | None = None,
        on_stop: Callable[[str], Any] | None = None,
        on_relaunch: Callable[[str], Any] | None = None,
    ):
        self._config = config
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
        self._default_model = default_model
        self._on_end = on_end
        self._showing = showing
        self._messages = messages
        self._on_stop = on_stop
        self._on_relaunch = on_relaunch
        self._evidence = EvidenceCheck()
        self._slots = asyncio.Semaphore(config.max_concurrent)
        self._records: dict[str, WorkerTaskRecord] = {}
        self._ledger: dict[str, WorkerTaskRecord] = {}
        self._active: dict[str, asyncio.Task] = {}
        self._warming: set[asyncio.Task] = set()
        self._inbox: dict[str, list[str]] = {}
        self._restored: set[str] = set()
        self._relaunching: set[str] = set()
        self._relaunch_asks: dict[str, tuple[str | None, bool]] = {}
        self._owner_rounds: set[str] = set()
        if worker is not None:
            worker.bind(
                WorkerQuestions(
                    worker.session,
                    bus,
                    self.message,
                    owner=lambda task_id: task_id in self._owner_rounds,
                    clock=clock,
                )
            )

    async def submit(self, request: TaskRequest) -> WorkerTaskRecord:
        """Queues `request` and returns its task record.

        A task submitted while usage is spent yields a failed record with the error
        `usage paused`. A worker role at its daily cap yields a failed record with the error
        `daily worker budget reached`. A companion whose start names `opus` runs on
        `persistent_model`.
        """
        if request.persistent and request.model == "opus":
            request = request.model_copy(update={"model": self._config.persistent_model})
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

    async def recent(self, since: float) -> list[WorkerEvent]:
        """Returns the events of the tasks finished after `since`, newest first.

        A task that reads `done`, `failed` or `cancelled` in the store is listed.
        """
        finished = await self._tasks.finished_since(since)
        return [
            self._event(record, False, False, record.finished_ts or record.created_ts)
            for record in reversed(finished)
            if record.status in TERMINAL_STATUSES
        ]

    def running(self) -> list[WorkerTaskRecord]:
        """Returns the records of queued and running tasks, oldest first."""
        return list(self._records.values())

    def all(self) -> list[WorkerTaskRecord]:
        """Returns the latest record of every task accepted this run, oldest first."""
        return list(self._ledger.values())

    def companions(self) -> list[WorkerTaskRecord]:
        """Returns the living persistent tasks of this run, oldest first.

        A living task is queued, running or waiting.
        """
        return [
            record
            for record in self._ledger.values()
            if record.persistent and record.status in ("queued", "running", "waiting")
        ]

    def open_finished(self) -> list[WorkerTaskRecord]:
        """Returns the done tasks of this run whose session stays open, oldest first."""
        sessions = self._worker.sessions()
        return [
            record
            for record in self._ledger.values()
            if record.status == "done"
            and not record.persistent
            and record.task_id in sessions
            and sessions[record.task_id].opened
        ]

    async def message(
        self, task_id: str, text: str, sender: TaskMessageSender | None = None
    ) -> str:
        """Sends `text` to the task and returns the line the caller reads.

        With `sender` and `messages`, a message to a known, live task is logged.
        """
        record = self._ledger.get(task_id)
        if record is None:
            record = await self._tasks.get(task_id)
            if record is None:
                return f"Task {task_id} is unknown."
            record = record.model_copy(
                update={"session_id": record.session_id or await self._tasks.session(task_id)}
            )
            self._ledger[task_id] = record
        if record.status in ("cancelled", "failed"):
            return f"Task {task_id} has {record.status}; relaunch it or start a new task."
        if sender is not None and self._messages is not None:
            await self._messages.append(task_id, self._clock(), sender, text)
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

    async def note(self, task_id: str, text: str):
        """Puts `text` in the task's inbox.

        A running round reads it at its next step, a later round with its first query.
        """
        self._inbox.setdefault(task_id, []).append(text)
        if task_id in self._active:
            await self._worker.flush(task_id)

    async def live(self, task_id: str) -> bool:
        """Returns whether `task_id` is a known task that has not cancelled or failed."""
        record = self._ledger.get(task_id) or await self._tasks.get(task_id)
        return record is not None and record.status not in ("cancelled", "failed")

    async def steer(self, task_id: str, text: str, owner: str) -> str:
        """Sends the owner's own words to the task and returns the line the caller reads.

        For a known task that has not cancelled or failed, publishes
        `WorkerNotice(kind="owner_message")`. A running, waiting or
        finished task's running or next round becomes the owner's round. When the task has an open
        question, the words answer it; at every other time they go through `message`, headed
        so the worker reads them as `owner`'s. With `messages`, the owner's words to a live task
        are logged once, as his.
        """
        words = f"{owner} writes to you directly: {text}"
        record = self._ledger.get(task_id) or await self._tasks.get(task_id)
        if record is None:
            return await self.message(task_id, words)
        core = record.core or task_id
        if record.status not in ("cancelled", "failed"):
            self._bus.publish(
                WorkerNotice(
                    ts=self._clock(),
                    task_id=task_id,
                    core=record.core,
                    kind="owner_message",
                    text=f"{owner} wrote to {core}: {text}",
                )
            )
        if record.status in ("running", "waiting", "done"):
            self._owner_rounds.add(task_id)
        if self._messages is not None and record.status not in ("cancelled", "failed"):
            await self._messages.append(task_id, self._clock(), "owner", text)
        if await self._worker.questions.answer(task_id, words):
            return f"Answered; {core} continues."
        return await self.message(task_id, words)

    async def answer(
        self, task_id: str, answer: str, sender: TaskMessageSender | None = None
    ) -> bool:
        """Answers the task's oldest open question; returns whether one was open.

        With `sender` and `messages`, an answer that reaches a question is logged.
        """
        answered = await self._worker.questions.answer(task_id, answer)
        if answered and sender is not None and self._messages is not None:
            await self._messages.append(task_id, self._clock(), sender, answer)
        return answered

    async def cancel(self, task_id: str, *, end: bool = True) -> bool:
        """Cancels the task, interrupting its session when it runs, or closes its idle session.

        Every cancel of a known task runs `on_stop`, whatever it returns.

        Args:
            task_id: The task to cancel.
            end: Whether the task's session end runs `on_end`.

        Returns:
            Whether the task was queued or running, a held result was dropped, a waiting
            companion ended, or a finished task's open session closed.
        """
        self._inbox.pop(task_id, None)
        self._relaunch_asks.pop(task_id, None)
        record = self._ledger.get(task_id)
        stored = record if record is not None else await self._tasks.get(task_id)
        active = self._active.pop(task_id, None)
        if active is not None:
            await self._worker.interrupt(task_id)
            active.cancel()
            await asyncio.wait([active])
            record = self._ledger.get(task_id)
            await self._worker.close(task_id)
            if record is not None and record.persistent:
                await self._worker.drop(task_id)
            if record is not None and record.status in ACTIVE:
                await self._change(record, status="cancelled", finished_ts=time.time())
            if end:
                await self._end(task_id)
            return True
        if record is not None and record.status == "waiting":
            await self._retire(task_id)
            return True
        if record is not None and record.status in ACTIVE:
            await self._worker.close(task_id)
            await self._change(record, status="cancelled", finished_ts=time.time())
            if end:
                await self._end(task_id)
            return True
        if stored is not None and stored.held:
            await self._worker.close(task_id)
            await self._change(stored, quiet=True, status="cancelled", held=False)
            logger.info("Task {} held result dropped", task_id)
            if end:
                await self._end(task_id)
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
            await self._closed(task_id)
            self._stop(task_id)
            if end:
                await self._end(task_id)
            return True
        if stored is not None:
            self._stop(task_id)
        return False

    async def release(self, task_id: str):
        """Marks the held result of `task_id` as delivered.

        Its session's normal idle time starts now.
        """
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
        session = self._worker.session(task_id)
        if session is not None:
            session.last_activity = self._clock()

    def touch(self, task_id: str):
        """Starts the task's idle clock again from now."""
        session = self._worker.session(task_id)
        if session is not None:
            session.last_activity = self._clock()

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Returns the task's latest record, from this run or an earlier one."""
        record = self._ledger.get(task_id)
        if record is not None:
            return record
        return await self._tasks.get(task_id)

    async def adopt(self, task_id: str):
        """Brings a stored companion into this run and warms its session.

        Reads the task's stored record, gives it a core and keeps it in the ledger through a
        quiet change; `warm` opens its session in the background.
        """
        record = await self._tasks.get(task_id)
        if record is None:
            return
        core = self._cores.assign(task_id)
        record = await self._change(record, quiet=True, core=core)
        task = asyncio.create_task(self._worker.warm(record))
        self._warming.add(task)
        task.add_done_callback(self._warming.discard)

    async def relaunch(
        self,
        task_id: str,
        effort: Effort | None = None,
        model: WorkerModel | None = None,
        note: str | None = None,
        writes: list[str] | None = None,
        sender: TaskMessageSender | None = None,
    ) -> str:
        """Starts the task again at a new effort or model, resuming its session.

        Returns the line the caller reads. `writes`, when given, replaces the task's write
        folders; the session then reopens with the write tools for them, and the relaunch
        message names them. With `note`, `sender` and `messages`, the note is logged as a
        message. A relaunch of a started task runs `on_relaunch`, so the staged actions of its
        earlier run leave the gate and the outcome of an approved action reaches the relaunched
        task. The task's record reads `queued` from the relaunch until its new round starts, so
        a message in that window waits in its inbox. A relaunch in that window merges its note
        and its write grant into the waiting round; the latest effort, model and write folders
        win. A relaunch that lands as a round starts restarts that round with its note and its
        write grant.
        """
        self._inbox.pop(task_id, None)
        record = self._ledger.get(task_id)
        if record is None:
            record = await self._tasks.get(task_id)
            if record is None:
                return f"Task {task_id} is unknown."
            self._ledger[task_id] = record
        effort = record.effort if effort is None else effort
        model = record.model if model is None else model
        writes = record.writes if writes is None else writes
        granted = writes != record.writes
        label = model or "the worker role's model"
        if record.status == "queued":
            asked = self._relaunch_asks.get(task_id)
            if asked is not None:
                self._relaunch_asks[task_id] = (note or asked[0], asked[1] or granted)
            stored = record.model_copy(
                update={"effort": effort, "model": model, "writes": writes}
            )
            self._ledger[task_id] = stored
            await self._tasks.upsert(stored)
            if asked is not None and note and sender is not None and self._messages is not None:
                await self._messages.append(task_id, self._clock(), sender, note)
            return f"Task {task_id} will run at effort {effort} with {label}."
        active = self._active.pop(task_id, None)
        if active is not None:
            self._relaunching.add(task_id)
            await self._worker.interrupt(task_id)
            active.cancel()
            await asyncio.wait([active])
            self._relaunching.discard(task_id)
        stored = record.model_copy(
            update={
                "effort": effort,
                "model": model,
                "writes": writes,
                "status": "queued",
                "round": record.round + 1,
            }
        )
        self._ledger[task_id] = stored
        if self._on_relaunch is not None:
            self._on_relaunch(task_id)
        await self._worker.close(task_id)
        self._worker.forget(task_id)
        await self._tasks.upsert(stored)
        self._relaunch_asks[task_id] = (note, granted)
        if note and sender is not None and self._messages is not None:
            await self._messages.append(task_id, self._clock(), sender, note)
        self._active[task_id] = asyncio.create_task(self._execute(task_id, None))
        extra = f" and may change files inside {', '.join(writes)}" if granted else ""
        return (
            f"Task {task_id} starts again at effort {effort} with {label}{extra}; its result "
            "comes back like a result."
        )

    async def run_idle_close(self):
        """Closes the idle worker sessions on a fixed tick, forever.

        A waiting companion whose session closes retires; every other closed session runs
        `on_end`. A waiting companion whose session never opened retires once
        `persistent_idle_s` passes from the end of its last round.
        """
        while True:
            await self._sleep(IDLE_TICK_S)
            companions = {
                record.task_id for record in self.companions() if record.status == "waiting"
            }
            closed = await self._worker.close_idle(
                self._clock(), self._held_on_ask(), self._showing(), companions
            )
            for task_id in closed:
                if task_id in companions:
                    await self._retire(task_id)
                else:
                    await self._closed(task_id)
                    await self._end(task_id)
            limit = self._config.persistent_idle_s
            if isinstance(limit, float):
                now = self._clock()
                for task_id in companions.difference(closed):
                    record = self._ledger[task_id]
                    session = self._worker.session(task_id)
                    if session is not None and session.opened:
                        continue
                    if now - (record.finished_ts or record.created_ts) > limit:
                        await self._retire(task_id)

    async def _retire(self, task_id: str):
        """Ends a companion: closes its session, drops its handover and stores it done."""
        record = self._ledger.get(task_id)
        if record is None:
            record = await self._tasks.get(task_id)
            if record is None:
                return
        await self._worker.close(task_id)
        await self._worker.drop(task_id)
        await self._change(record, quiet=True, status="done", finished_ts=time.time())
        self._stop(task_id)
        self._cores.free(task_id)
        await self._end(task_id)
        logger.info("Task {} ended", task_id)

    async def _closed(self, task_id: str):
        """Publishes one quiet `done` event for a finished task whose session closed.

        The task's core number returns to the free numbers.
        """
        self._cores.free(task_id)
        record = self._ledger.get(task_id)
        if record is not None and record.status == "done":
            await self._change(record, quiet=True, held=record.held)

    async def _end(self, task_id: str):
        """Runs `on_end` for the task when it is set."""
        if self._on_end is not None:
            await self._on_end(task_id)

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

    async def close(self, *, end: bool = True):
        """Cancels every queued and running task and closes every open session.

        With `end`, every waiting companion retires; `close(end=False)` keeps them in the store
        for a reload.
        """
        for record in list(self._ledger.values()):
            if record.status in ACTIVE:
                await self.cancel(record.task_id, end=False)
        if end:
            for record in self.companions():
                if record.status == "waiting":
                    await self._retire(record.task_id)
        for task_id in list(self._ledger):
            session = self._worker.session(task_id)
            opened = session is not None and session.opened
            await self._worker.close(task_id)
            if opened:
                await self._closed(task_id)

    async def _execute(self, task_id: str, prompt: str | None):
        """Runs one round of the task: the brief, a message, the restart line or a relaunch."""
        record = self._ledger[task_id]
        try:
            async with self._slots:
                record = self._ledger[task_id]
                asked = self._relaunch_asks.pop(task_id, None)
                if asked is not None:
                    prompt = self._relaunch_prompt(record, *asked)
                restored = task_id in self._restored
                self._restored.discard(task_id)
                keep_round = record.status == "queued" or restored
                round_number = record.round if keep_round else record.round + 1
                core = record.core
                if record.status != "running":
                    core = self._cores.assign(task_id)
                self._ledger[task_id] = record.model_copy(update={"status": "running"})
                record = await self._change(
                    record,
                    status="running",
                    round=round_number,
                    core=core,
                    started_ts=record.started_ts or time.time(),
                    finished_ts=None,
                    held=False,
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
                    owner = task_id in self._owner_rounds
                    status = "waiting" if record.persistent else "done"
                    update = {"status": status, "finished_ts": time.time()}
                    if owner:
                        update["held"] = True
                    await self._change(record, by_owner=owner, **update)
        except asyncio.CancelledError:
            if task_id not in self._relaunching:
                await self._change(
                    record,
                    by_owner=task_id in self._owner_rounds,
                    status="cancelled",
                    finished_ts=time.time(),
                )
            raise
        except UsagePausedError:
            logger.info("Task {} failed: usage paused", task_id)
            await self._change(
                record,
                by_owner=task_id in self._owner_rounds,
                status="failed",
                finished_ts=time.time(),
                error="usage paused",
            )
        except Exception as error:
            logger.exception("Task {} failed", task_id)
            await self._change(
                record,
                by_owner=task_id in self._owner_rounds,
                status="failed",
                finished_ts=time.time(),
                error=_line(error),
            )
        finally:
            if self._active.get(task_id) is asyncio.current_task():
                del self._active[task_id]
                owner = task_id in self._owner_rounds
                self._owner_rounds.discard(task_id)
                record = self._ledger.get(task_id)
                inbox = self._inbox.get(task_id)
                if (
                    record is not None
                    and record.status in ("done", "waiting", "running")
                    and inbox
                ):
                    text = inbox.pop(0)
                    if owner:
                        self._owner_rounds.add(task_id)
                    self._active[task_id] = asyncio.create_task(self._execute(task_id, text))
                elif record is not None and record.status in ("cancelled", "failed"):
                    for _ in self._inbox.pop(task_id, []):
                        logger.info(
                            "Task {} dropped a message after it {}", task_id, record.status
                        )

    def _relaunch_prompt(self, record: WorkerTaskRecord, note: str | None, granted: bool) -> str:
        writes = f"You may now change files inside {', '.join(record.writes)}. " if granted else ""
        return RELAUNCH_PROMPT.format(
            effort=record.effort,
            model=record.model or "the worker role's model",
            writes=writes,
            note=f"{note} " if note else "",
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

    def _held_on_ask(self) -> set[str]:
        """Returns the ids of the held `on_ask` tasks of this run."""
        return {
            task_id
            for task_id, record in self._ledger.items()
            if record.held and record.deliver == "on_ask"
        }

    async def _change(
        self,
        record: WorkerTaskRecord,
        by_owner: bool = False,
        quiet: bool = False,
        **update,
    ) -> WorkerTaskRecord:
        """Stores `record` with `update`, keeps it in the ledger and publishes its `WorkerEvent`.

        A `done` or `waiting` record of an `on_ask` task is stored held. `by_owner` marks the
        event of an owner round's end. A quiet change publishes an event carrying the status
        change alone, with speech, detail, sources, places, evidence and its note empty; the
        stored record keeps its fields.
        """
        record = record.model_copy(update=update)
        if (
            record.status in ("done", "waiting")
            and record.deliver == "on_ask"
            and "held" not in update
        ):
            record = record.model_copy(update={"held": True})
        await self._tasks.upsert(record)
        self._ledger[record.task_id] = record
        if record.status in ACTIVE:
            self._records[record.task_id] = record
        else:
            self._records.pop(record.task_id, None)
        if record.status in ("cancelled", "failed"):
            self._stop(record.task_id)
            self._cores.free(record.task_id)
        logger.info("Task {} {}", record.task_id, record.status)
        self._bus.publish(self._event(record, quiet, by_owner, time.time()))
        return record

    def _event(
        self, record: WorkerTaskRecord, quiet: bool, by_owner: bool, ts: float
    ) -> WorkerEvent:
        """Returns the `WorkerEvent` of `record` stamped `ts`."""
        return WorkerEvent(
            ts=ts,
            task_id=record.task_id,
            conversation_id=record.conversation_id,
            origin_turn_id=record.origin_turn_id,
            status=record.status,
            effort=record.effort,
            summary=f"{record.status}: {' '.join(record.question.split())}",
            speech=None if quiet else record.speech,
            detail=None if quiet else record.detail,
            sources=[] if quiet else record.sources,
            priority=3 if record.status == "done" else 2,
            cost_usd=record.cost_usd,
            error=record.error,
            core=record.core,
            model=record.model or self._default_model,
            started_by=record.started_by,
            round=record.round,
            deliver=record.deliver,
            evidence_note=None if quiet else record.evidence_note,
            evidence_misses=[] if quiet else record.evidence_misses,
            places=[] if quiet else record.places,
            by_owner=by_owner,
            quiet=quiet,
            started_ts=record.started_ts,
            finished_ts=record.finished_ts,
        )

    def _stop(self, task_id: str):
        """Runs `on_stop` for the task unless it is being relaunched."""
        if self._on_stop is not None and task_id not in self._relaunching:
            self._on_stop(task_id)


def _line(error: Exception) -> str:
    return f"{type(error).__name__}: {error}".splitlines()[0]
