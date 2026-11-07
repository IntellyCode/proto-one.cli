from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.literals import HumourType


class HumourAttempt(BaseModel):
    """One tagged humour attempt of the responder, as stored in `humour_attempts`.

    `outcome` is set from the next user turn's signals.
    """

    turn_id: str
    type: HumourType
    outcome: Literal["landed", "missed", "neutral"] | None
    ts: float
