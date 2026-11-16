import inspect
from pathlib import Path

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.task_admission import TaskAdmission
from jarvis.brain.task_origin import TaskOrigin
from jarvis.brain.task_tools import TaskTools
from jarvis.contracts import FaceFrame, HumanState, TaskPort, TaskRequest, WorkerTaskRecord
from jarvis.memory.turn_log import TurnLog
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.contracts.samples import EXPRESSION, TS

HUMAN_STATE = HumanState(
    ts=TS,
    present=True,
    n_people=1,
    identity="owner",
    identity_conf=0.9,
    attention="screen",
    head_yaw_deg=2.0,
    head_pitch_deg=-5.0,
    expression=EXPRESSION,
    activity="typing",
    activity_conf=0.7,
    description="Denis is typing and looking at the screen.",
    description_source="template",
    description_age_s=0.5,
)


class FakeTasks:
    """In-memory `TaskPort`: queues every request, or refuses it while `refuse` is set."""

    def __init__(self):
        self.records: list[WorkerTaskRecord] = []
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
        self.open_ids: set[str] = set()
        self.question_open = True
        self.refuse = False

    async def submit(self, request: TaskRequest) -> WorkerTaskRecord:
        """Stores `request` as queued, or as failed while refusing, and returns its record."""
        record = WorkerTaskRecord(
            **request.model_dump(),
            core="Core 1",
            status="failed" if self.refuse else "queued",
            started_ts=None,
            finished_ts=None,
            speech=None,
            detail=None,
            sources=[],
            cost_usd=None,
            error="daily worker budget reached" if self.refuse else None,
            injected_ids=[],
        )
        self.records.append(record)
        return record

    async def message(self, task_id: str, text: str, sender: str | None = None) -> str:
        """Records the message and returns the line the caller reads."""
        self.messages.append((task_id, text))
        self.senders.append(sender)
        return f"Sent to {task_id}; its reply comes back like a result."

    async def answer(self, task_id: str, answer: str, sender: str | None = None) -> bool:
        """Records the answer and returns whether the task had an open question."""
        self.answers.append((task_id, answer))
        self.senders.append(sender)
        return self.question_open

    async def release(self, task_id: str):
        """Records that the held result was delivered."""
        self.released.append(task_id)

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Returns the latest record of `task_id`, from this run or an earlier one."""
        return next(
            (record for record in [*self.earlier, *self.records] if record.task_id == task_id),
            None,
        )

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

    def running(self) -> list[WorkerTaskRecord]:
        """Returns the queued and running records."""
        return [record for record in self.records if record.status in ("queued", "running")]

    def all(self) -> list[WorkerTaskRecord]:
        """Returns every stored record."""
        return list(self.records)

    def companions(self) -> list[WorkerTaskRecord]:
        """Returns the living persistent records, oldest first."""
        return [
            record
            for record in [*self.earlier, *self.records]
            if record.persistent and record.status in ("queued", "running", "waiting")
        ]

    def open_finished(self) -> list[WorkerTaskRecord]:
        """Returns the done records named in `open_ids`."""
        return [
            record
            for record in self.records
            if record.status == "done" and record.task_id in self.open_ids
        ]

    async def cancel(self, task_id: str) -> bool:
        """Records the cancel and returns whether the task was active."""
        self.cancelled.append(task_id)
        return any(record.task_id == task_id for record in self.running())


def make_task_tools(
    tasks: TaskPort | None,
    turns: TurnLog,
    speakers: SpeakerRuns | None = None,
    started_by: str = "quick",
    root: Path = Path("/"),
    auto: bool = False,
    owner_label: str = "the owner",
) -> TaskTools:
    """Returns `TaskTools` over `tasks` and `turns` for tests of the responder's tools."""

    async def origin() -> TaskOrigin:
        return TaskOrigin(
            conversation_id="C-1", origin_turn_id="T-4", requester_turn_id="T-4"
        )

    return TaskTools(
        tasks,
        TaskAdmission(root=root, trusted=[], auto=auto),
        OwnerTurn(turns, speakers),
        origin,
        started_by,
        owner_label,
    )


class FakeLexicon:
    """`Lexicon` stand-in: a fixed terms line and a record of every `correct_now` call."""

    def __init__(self, terms: str = "Names and terms Denis uses: Knightian, Ellsberg"):
        self.terms = terms
        self.corrections: list[tuple[str, str, str | None]] = []

    def terms_line(self, budget_tokens: int) -> str:
        """Returns the fixed terms line."""
        return self.terms

    async def correct_now(self, heard: str, meant: str, turn_id: str | None) -> str:
        """Records the correction and returns the responder's line."""
        self.corrections.append((heard, meant, turn_id))
        return f"Saved: {heard} now reads as {meant}."


class FakeFaces:
    """`FaceSourcePort` holding one fixed human state."""

    def __init__(self, state: HumanState | None):
        self.state = state

    def window(self, ms: int) -> list[FaceFrame]:
        """Returns no frames."""
        return []

    def latest_state(self) -> HumanState | None:
        """Returns the fixed state."""
        return self.state


def same_shape(implementation: type, port: type, names: list[str]) -> bool:
    """Returns whether each named method of `implementation` matches `port` in parameters and kind.

    A port method annotated as returning an async iterator matches an async generator.
    """
    for name in names:
        ours, theirs = getattr(implementation, name), getattr(port, name)
        if list(inspect.signature(ours).parameters) != list(inspect.signature(theirs).parameters):
            return False
        if inspect.iscoroutinefunction(theirs) != inspect.iscoroutinefunction(ours):
            return False
        streams = "AsyncIterator" in str(inspect.signature(theirs).return_annotation)
        if streams != inspect.isasyncgenfunction(ours):
            return False
    return True
