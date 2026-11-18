from pydantic import BaseModel

from jarvis.contracts.literals import IdentityBand


class HeardRun(BaseModel):
    """One speaker's consecutive words within a committed turn.

    `display` is the person's name or `Guest N`, and `band` the identity band of the run's
    segments. `speech_s` is the summed length of the run's labelled segments, 0.0 for a run
    without labels.
    """

    person_id: str | None
    display: str
    band: IdentityBand
    text: str
    start_ts: float
    end_ts: float
    speech_s: float = 0.0
