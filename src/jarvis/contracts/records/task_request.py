from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.literals import Effort, TaskDelivery, TaskKind, WorkerModel


class TaskRequest(BaseModel):
    """A question handed to a background worker at a chosen effort.

    `started_by` names the self that started the task: `quick` for System 1, `reflection` for
    System 2. The task's result goes to that self.

    `said` holds the words that started the task, as heard. `done_when` states what finished
    work looks like. `cwd` is the folder the worker works in, or None for the default folder.
    `writes` lists the paths the worker may write. `deliver` is `now` for a result raised as it
    arrives and `on_ask` for a result kept until the owner asks. `session_id` is the Claude
    session the worker runs in, once it has one. `model` is the model alias the task's worker
    runs with; None runs the worker role's model from `claude.roles.worker`. `round` counts the
    task's rounds of work, 1 for the first.
    """

    task_id: str
    conversation_id: str | None
    origin_turn_id: str | None
    question: str
    kind: TaskKind
    effort: Effort
    created_ts: float
    started_by: Literal["quick", "reflection"]
    said: str = ""
    done_when: str = ""
    cwd: str | None = None
    writes: list[str] = []
    deliver: TaskDelivery = "now"
    session_id: str | None = None
    model: WorkerModel | None = None
    round: int = 1
