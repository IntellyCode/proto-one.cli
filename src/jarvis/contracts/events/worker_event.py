from typing import Literal

from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import Effort, TaskKind, TaskStatus


class WorkerEvent(Event):
    """A status change of a background task; `summary` is one line, `core` the display name."""

    task_id: str
    conversation_id: str | None
    origin_turn_id: str | None
    kind: TaskKind
    status: TaskStatus
    effort: Effort
    summary: str
    speech: str | None
    detail: str | None
    sources: list[str]
    priority: Literal[1, 2, 3]
    cost_usd: float | None
    error: str | None
    core: str | None = None
    started_by: Literal["quick", "reflection"] = "quick"
