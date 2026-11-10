from pydantic import BaseModel

from jarvis.contracts.literals import IdentityBand


class HeardRun(BaseModel):
    """One speaker's consecutive words within a committed turn.

    `display` is the person's name or `Guest N`, and `band` the identity band of the run's
    segments.
    """

    person_id: str | None
    display: str
    band: IdentityBand
    text: str
    start_ts: float
    end_ts: float
