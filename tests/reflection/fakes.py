from jarvis.contracts import (
    TaskRequest,
    Thought,
    ThoughtFate,
    TurnRecord,
    WorkerEvent,
    WorkerNotice,
    WorkerNoticeKind,
    WorkerTaskRecord,
)

NOW = 1000.0


def thought(
    thought_id: str = "R-1",
    level: str = "background",
    text: str = "The talk is heading to the 2019 paper.",
    conversation_id: str = "C-1",
) -> Thought:
    return Thought(
        thought_id=thought_id,
        conversation_id=conversation_id,
        level=level,
        text=text,
        grounds="the wiki page Methods/Smith2019.md" if level == "second" else None,
        as_of_turn_id="T-1",
        fate="queued",
        created_ts=NOW,
    )


def record(
    task_id: str = "K-1",
    status: str = "running",
    started_by: str = "quick",
    question: str = "Who wrote the Smith paper?",
) -> WorkerTaskRecord:
    return WorkerTaskRecord(
        task_id=task_id,
        conversation_id="C-1",
        origin_turn_id="T-1",
        question=question,
        effort="low",
        model="sonnet",
        started_by=started_by,
        created_ts=NOW - 30.0,
        status=status,
        started_ts=NOW - 20.0,
        finished_ts=None if status in ("queued", "running") else NOW - 1.0,
        speech="Smith wrote it." if status == "done" else None,
        detail="Smith, 2019, in full." if status == "done" else None,
        sources=["Methods/Smith2019.md"] if status == "done" else [],
        cost_usd=None,
        error=None,
        injected_ids=[],
    )


def worker_event(
    task_id: str = "K-1", status: str = "done", started_by: str = "reflection"
) -> WorkerEvent:
    return WorkerEvent(
        ts=NOW,
        task_id=task_id,
        conversation_id="C-1",
        origin_turn_id="T-1",
        status=status,
        effort="low",
        model="sonnet",
        summary="Smith wrote the paper.",
        speech="Smith wrote it.",
        detail="Smith, 2019, in full.",
        sources=["Methods/Smith2019.md"],
        priority=3,
        cost_usd=None,
        error=None,
        started_by=started_by,
    )


def worker_notice(
    task_id: str = "K-1",
    kind: WorkerNoticeKind = "quiet",
    text: str = "",
    core: str | None = "Core 1",
    by_owner: bool = False,
) -> WorkerNotice:
    return WorkerNotice(
        ts=NOW, task_id=task_id, core=core, kind=kind, text=text, by_owner=by_owner
    )


class FakeTurns:
    """`TurnLog` stand-in holding fixed turns."""

    def __init__(self, *records: TurnRecord):
        self.records = list(records)

    async def get(self, turn_id: str) -> TurnRecord | None:
        """Returns the turn with `turn_id`, or None."""
        return next((turn for turn in self.records if turn.turn_id == turn_id), None)

    async def conversation(self, conversation_id: str) -> list[TurnRecord]:
        """Returns the turns of one conversation."""
        return [turn for turn in self.records if turn.conversation_id == conversation_id]


class FakeThoughtStore:
    """`ThoughtStore` stand-in recording every write."""

    def __init__(self):
        self.added: list[Thought] = []
        self.fates: list[tuple[str, ThoughtFate, str | None]] = []

    async def add(self, thought: Thought):
        """Records the thought."""
        self.added.append(thought)

    async def set_fate(self, thought_id: str, fate: ThoughtFate, ts: float, voiced_turn_id=None):
        """Records the fate and the voicing turn."""
        self.fates.append((thought_id, fate, voiced_turn_id))


class FakeTasks:
    """`TaskPort` stand-in holding a list of records."""

    def __init__(self, records: list[WorkerTaskRecord] | None = None):
        self.records = records or []
        self.submitted: list[TaskRequest] = []
        self.cancelled: list[str] = []
        self.messages: list[tuple[str, str]] = []
        self.answers: list[tuple[str, str]] = []
        self.senders: list[str | None] = []
        self.released: list[str] = []
        self.relaunched: list[
            tuple[str, str | None, str | None, str | None]
            | tuple[str, str | None, str | None, str | None, list[str]]
        ] = []
        self.earlier: list[WorkerTaskRecord] = []

    async def submit(self, request: TaskRequest) -> WorkerTaskRecord:
        """Records the request and returns it as a queued record."""
        self.submitted.append(request)
        made = record(request.task_id, "queued", request.started_by, request.question)
        self.records.append(made)
        return made

    def running(self) -> list[WorkerTaskRecord]:
        """Returns the queued and running records."""
        return [r for r in self.records if r.status in ("queued", "running")]

    def all(self) -> list[WorkerTaskRecord]:
        """Returns every record."""
        return list(self.records)

    async def cancel(self, task_id: str) -> bool:
        """Records the cancel and returns whether the task was active."""
        self.cancelled.append(task_id)
        return any(record.task_id == task_id for record in self.running())

    async def message(self, task_id: str, text: str, sender: str | None = None) -> str:
        """Records the message and returns the line the caller reads."""
        self.messages.append((task_id, text))
        self.senders.append(sender)
        return f"Sent to {task_id}; its reply comes back like a result."

    async def answer(self, task_id: str, answer: str, sender: str | None = None) -> bool:
        """Records the answer and returns whether the task had an open question."""
        self.answers.append((task_id, answer))
        self.senders.append(sender)
        return True

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Returns the latest record of `task_id`, from this run or an earlier one."""
        return next(
            (
                record
                for record in [*self.earlier, *self.records]
                if record.task_id == task_id
            ),
            None,
        )

    async def release(self, task_id: str):
        """Records that the held result was delivered."""
        self.released.append(task_id)

    async def relaunch(
        self,
        task_id: str,
        effort: str | None,
        model: str | None,
        note: str | None,
        writes: list[str] | None = None,
        sender: str | None = None,
    ) -> str:
        """Records the relaunch and returns the line the caller reads."""
        self.senders.append(sender)
        if writes is None:
            self.relaunched.append((task_id, effort, model, note))
        else:
            self.relaunched.append((task_id, effort, model, note, writes))
        return (
            f"Task {task_id} starts again at effort {effort} with {model}; "
            "its result comes back like a result."
        )
