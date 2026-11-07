from pydantic import BaseModel

from jarvis.contracts.literals import Effort, TaskKind


class TaskRequest(BaseModel):
    """A question handed to a background worker at a chosen effort."""

    task_id: str
    conversation_id: str | None
    origin_turn_id: str | None
    question: str
    kind: TaskKind
    effort: Effort
    created_ts: float
