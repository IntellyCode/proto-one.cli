from typing import Literal

from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import Effort, TaskDelivery, TaskKind, TaskStatus
from jarvis.contracts.records.place_note import PlaceNote


class WorkerEvent(Event):
    """A status change of a background task; `summary` is one line, `core` the display name.

    `round`, `deliver`, `evidence_note`, `evidence_misses` and `places` carry the task record's
    fields of the same names.
    """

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
    round: int = 1
    deliver: TaskDelivery = "now"
    evidence_note: str | None = None
    evidence_misses: list[str] = []
    places: list[PlaceNote] = []
