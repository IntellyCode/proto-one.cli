from pydantic import BaseModel

from jarvis.contracts.records.heard_run import HeardRun


class Heard(BaseModel):
    """What a committed turn held: the runs of person and text, in spoken order.

    `typed` marks a turn typed at the keyboard by whoever sits at it; its one run carries the
    owner's label.
    """

    runs: list[HeardRun]
    typed: bool = False
