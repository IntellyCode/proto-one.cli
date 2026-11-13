from pydantic import BaseModel


class SpeakerCorrection(BaseModel):
    """A person's correction of who spoke one speech segment.

    `start_ts` and `end_ts` are the segment's wall-clock span, `attributed_id` the person the
    label named (None for a temporary guest) and `corrected_id` the person who spoke. `score` is
    the label's score, None for the `assumed` band, and `embedding` the segment's unit speaker
    embedding. `applied_ts` is when `IdentityPass` moved the segment, None until then.
    """

    segment_id: str
    start_ts: float
    end_ts: float
    attributed_id: str | None
    corrected_id: str
    turn_id: str
    ts: float
    score: float | None
    embedding: list[float]
    applied_ts: float | None
