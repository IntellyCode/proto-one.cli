import time
from collections.abc import Awaitable, Callable

from jarvis.bus import EventBus
from jarvis.contracts import WorkerNotice, WorkerQuestion
from jarvis.ids import new_id
from jarvis.workers.worker_session import WorkerSession

THINK_RESULT = (
    "[Lead] Your question is with the lead. Finish the parts of the task that stand without "
    "the answer, then end your turn with the output form and name the open question in "
    "`detail`; the answer arrives as your next message."
)


class WorkerQuestions:
    """The open questions of workers, each answered through the message port given at construction.

    `ask` records a question under `question_id`, or under a new id when none is given, and an
    approval question of the gate under its `action_id`; it raises the task session's question
    count, publishes `WorkerNotice(kind="question")` and returns `THINK_RESULT` at once.
    `answer` resolves the task's oldest open question that carries no `action_id`, sends its
    answer to the task through the port, lowers the question count and returns whether a
    question was open. `open` lists the task's open questions, oldest first, and `cancel` clears
    them. `owner` tells whether the task's running round is the owner's; a question raised in
    that round carries `by_owner`. `resolve` removes one named question and sends nothing. An
    approval question always reaches System 1; every other question raised in the owner's round
    carries `by_owner`.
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

    async def ask(
        self,
        task_id: str,
        core: str | None,
        text: str,
        question_id: str | None = None,
        action_id: str | None = None,
    ) -> str:
        """Records the question, marks the session busy and returns `THINK_RESULT`."""
        question = WorkerQuestion(
            question_id=question_id or new_id("Q"),
            task_id=task_id,
            core=core,
            text=text,
            asked_ts=self._clock(),
            action_id=action_id,
        )
        self._open.setdefault(task_id, []).append(question)
        session = self._sessions(task_id)
        if session is not None:
            session.questions += 1
        by_owner = self._owner(task_id) if self._owner is not None else False
        self._bus.publish(
            WorkerNotice(
                ts=self._clock(),
                task_id=task_id,
                core=core,
                kind="question",
                text=text,
                question_id=question.question_id,
                by_owner=by_owner and action_id is None,
                action_id=action_id,
            )
        )
        return THINK_RESULT

    async def answer(self, task_id: str, text: str) -> bool:
        """Sends `text` to the task as the answer to its oldest open question."""
        questions = self._open.get(task_id, [])
        waiting = next((q for q in questions if q.action_id is None), None)
        if waiting is None:
            return False
        self._remove(task_id, waiting)
        if self._message is not None:
            await self._message(task_id, f"The answer to your question: {text}")
        return True

    def resolve(self, task_id: str, question_id: str) -> bool:
        """Removes the question `question_id` of the task without sending anything.

        Returns whether the question was open.
        """
        question = next(
            (q for q in self._open.get(task_id, []) if q.question_id == question_id), None
        )
        if question is None:
            return False
        self._remove(task_id, question)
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

    def _remove(self, task_id: str, question: WorkerQuestion):
        questions = self._open[task_id]
        questions.remove(question)
        if not questions:
            del self._open[task_id]
        session = self._sessions(task_id)
        if session is not None and session.questions > 0:
            session.questions -= 1
