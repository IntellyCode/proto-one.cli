from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import WorkerNoticeKind


class WorkerNotice(Event):
    """A task's notice: quiet, a question, an owner's message, or a stopped task's action outcome.

    `question_id` names the question. `by_owner` marks a question raised during a round the owner
    started; it stays in the worker view for the owner. `action_id` names the staged action of an
    approval question, which System 1 reads as an `[Approval <id>]` line, and the action of an
    `outcome` notice, which System 1 reads as a `[Task]` line.
    """

    task_id: str
    core: str | None
    kind: WorkerNoticeKind
    text: str
    question_id: str | None = None
    by_owner: bool = False
    action_id: str | None = None
