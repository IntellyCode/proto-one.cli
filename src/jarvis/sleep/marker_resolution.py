from typing import Literal

from pydantic import BaseModel, field_validator


class MarkerResolution(BaseModel):
    """The ingest query's decision on one or more remember markers that ask for one thing.

    `add` stores `text` as a new fact about `subject` that carries `related_ids`; `strengthen`
    raises the importance of the fact `target_id`, which already states it; `update` replaces the
    fact or episode `target_id` with `text`; `lessons` leaves the markers to the lessons
    consolidator; `unresolved` stores a question for the next conversation built from `reason`.
    `importance` is on a 1 to 10 scale, 8 when the decision leaves it empty. `speaker_id`,
    `subject_id` and `visibility` follow `FactDraft`.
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
    speaker_id: str | None = None
    subject_id: str | None = None
    visibility: str = "shared"

    @field_validator("importance", mode="before")
    @classmethod
    def _importance(cls, value: object) -> object:
        """Gives an empty importance the default of 8."""
        return 8 if value is None else value
