from typing import Literal

from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import Effort, TaskDelivery, TaskStatus
from jarvis.contracts.records.place_note import PlaceNote


class WorkerEvent(Event):
    """A status change of a background task; `summary` is one line, `core` the display name.

    `round`, `deliver`, `evidence_note`, `evidence_misses` and `places` carry the task record's
    fields of the same names. `model` is the model alias the task's worker runs with. `by_owner`
    marks the end of a round the owner started from the worker view; System 1 holds its result,
    and no self wakes for it. `quiet` marks a status change that carries no result: a companion's
    end or its return after a reload; such an event holds no speech, detail, sources, evidence or
    places. `started_ts` and `finished_ts` are the task record's start and end timestamps, `None`
    while the task has not started or has not ended.
    """

    task_id: str
    conversation_id: str | None
    origin_turn_id: str | None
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
    model: str | None = None
    started_by: Literal["quick", "reflection"] = "quick"
    round: int = 1
    deliver: TaskDelivery = "now"
    evidence_note: str | None = None
    evidence_misses: list[str] = []
    places: list[PlaceNote] = []
    by_owner: bool = False
    quiet: bool = False
    started_ts: float | None = None
    finished_ts: float | None = None
