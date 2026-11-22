from pydantic import BaseModel

from jarvis.contracts.literals import IdentityBand


class SpeakerLabel(BaseModel):
    """The speaker of one complete sentence.

    `start_ts` and `end_ts` are the segment's wall-clock span. `display` is the person's name or
    `Guest N`; `person_id` is `None` for a voice that holds no person yet. `score` is the gallery
    similarity behind `band`, `None` for the `assumed` band.
    """

    segment_id: str
    start_ts: float
    end_ts: float
    person_id: str | None
    display: str
    band: IdentityBand
    score: float | None
