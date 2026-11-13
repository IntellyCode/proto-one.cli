from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import WorkerNoticeKind


class WorkerNotice(Event):
    """A running task's notice: quiet for a while, a question, or a message the owner wrote to it.

    `question_id` names the question. `by_owner` marks a question raised during a round the owner
    started; it stays in the worker view for the owner.
    """

    task_id: str
    core: str | None
    kind: WorkerNoticeKind
    text: str
    question_id: str | None = None
    by_owner: bool = False
