from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.literals import Effort, TaskKind


class TaskRequest(BaseModel):
    """A question handed to a background worker at a chosen effort.

    `started_by` names the self that started the task: `quick` for System 1, `reflection` for
    System 2. The task's result goes to that self.
    """

    task_id: str
    conversation_id: str | None
    origin_turn_id: str | None
    question: str
    kind: TaskKind
    effort: Effort
    created_ts: float
    started_by: Literal["quick", "reflection"]
