from typing import Literal

from pydantic import BaseModel


class MarkerResolution(BaseModel):
    """The ingest query's decision on one or more remember markers that ask for one thing.

    `add` stores `text` as a new fact about `subject` that links to `related_ids`; `strengthen`
    raises the importance of the fact `target_id`, which already states it; `update` replaces the
    fact or episode `target_id` with `text`; `lessons` leaves the markers to the lessons
    consolidator; `unresolved` stores a question for the next conversation built from `reason`.
    `importance` is on a 1 to 10 scale.
    """

    note_ids: list[str]
    outcome: Literal["add", "strengthen", "update", "lessons", "unresolved"]
    reason: str
    text: str | None = None
    subject: str | None = None
    importance: int = 8
    source_turn_ids: list[str] = []
    target_id: str | None = None
    related_ids: list[str] = []
