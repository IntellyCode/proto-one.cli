import time
from collections.abc import Awaitable, Callable

from jarvis.bus import EventBus
from jarvis.contracts import WorkerNotice, WorkerQuestion
from jarvis.ids import new_id
from jarvis.workers.worker_session import WorkerSession

THINK_RESULT = (
    "[Jarvis] Your question is with Jarvis. Finish the parts of the task that stand without "
    "the answer, then end your turn with the output form and name the open question in "
    "`detail`; the answer arrives as your next message."
)


class WorkerQuestions:
    """The open questions of workers, each answered through the message port given at construction.

    `ask` records a question, raises the task session's question count, publishes
    `WorkerNotice(kind="question")` and returns `THINK_RESULT` at once. `answer` resolves the
    task's oldest open question, sends its answer to the task through the port, lowers the
    question count and returns whether a question was open. `open` lists the task's open
    questions, oldest first, and `cancel` clears them. `owner` tells whether the task's
    running round is the owner's; a question raised in that round carries `by_owner`.
    """

    def __init__(
        self,
        sessions: Callable[[str], WorkerSession | None],
        bus: EventBus,
        message: Callable[[str, str], Awaitable[str]] | None = None,
        owner: Callable[[str], bool] | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self._sessions = sessions
        self._bus = bus
        self._message = message
        self._owner = owner
        self._clock = clock
        self._open: dict[str, list[WorkerQuestion]] = {}

    async def ask(self, task_id: str, core: str | None, text: str) -> str:
        """Records the question, marks the session busy and returns `THINK_RESULT`."""
        question = WorkerQuestion(
            question_id=new_id("Q"),
            task_id=task_id,
            core=core,
            text=text,
            asked_ts=self._clock(),
        )
        self._open.setdefault(task_id, []).append(question)
        session = self._sessions(task_id)
        if session is not None:
            session.questions += 1
        self._bus.publish(
            WorkerNotice(
                ts=self._clock(),
                task_id=task_id,
                core=core,
                kind="question",
                text=text,
                question_id=question.question_id,
                by_owner=self._owner(task_id) if self._owner is not None else False,
            )
        )
        return THINK_RESULT

    async def answer(self, task_id: str, text: str) -> bool:
        """Sends `text` to the task as the answer to its oldest open question."""
        questions = self._open.get(task_id)
        if not questions:
            return False
        questions.pop(0)
        if not questions:
            del self._open[task_id]
        session = self._sessions(task_id)
        if session is not None and session.questions > 0:
            session.questions -= 1
        if self._message is not None:
            await self._message(task_id, f"The answer to your question: {text}")
        return True

    def open(self, task_id: str) -> list[WorkerQuestion]:
        """Returns the task's open questions, oldest first."""
        return list(self._open.get(task_id, []))

    def cancel(self, task_id: str) -> None:
        """Clears the task's open questions."""
        questions = self._open.pop(task_id, [])
        session = self._sessions(task_id)
        if session is not None:
            session.questions = max(0, session.questions - len(questions))
