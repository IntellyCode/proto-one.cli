from typing import Literal

from pydantic import BaseModel


class TurnSignal(BaseModel):
    """One code-detected signal on a turn, as stored in the `turn_signals` table."""

    turn_id: str
    signal: Literal[
        "praise",
        "frustration",
        "challenge",
        "repair_request",
        "engaged_followup",
        "interruption",
        "laughter",
        "disengaged",
    ]
    confidence: float
    detector: str
    ts: float
