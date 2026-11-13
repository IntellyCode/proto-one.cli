from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import WorkerNoticeKind


class WorkerNotice(Event):
    """A running task's notice: quiet for a while, a question, or a session the owner entered.

    `question_id` names the question.
    """

    task_id: str
    core: str | None
    kind: WorkerNoticeKind
    text: str
    question_id: str | None = None
