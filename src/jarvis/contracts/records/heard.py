from pydantic import BaseModel

from jarvis.contracts.records.heard_run import HeardRun


class Heard(BaseModel):
    """What a committed turn held: the runs of person and text, in spoken order."""

    runs: list[HeardRun]
