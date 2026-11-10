from pydantic import BaseModel


class FactDraft(BaseModel):
    """One fact proposed by the ingest query, importance on a 1 to 10 scale.

    `speaker_id` and `subject_id` name the person who said it and the person it concerns;
    `visibility` is `private` or `shared`. The reply writes the labels of the transcript and
    `PersonLabels` replaces them by person ids.
    """

    text: str
    subject: str
    importance: int
    source_turn_ids: list[str]
    speaker_id: str | None = None
    subject_id: str | None = None
    visibility: str = "shared"
