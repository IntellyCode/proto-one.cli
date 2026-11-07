from pydantic import BaseModel

from jarvis.contracts.literals import HoldReason, TurnState


class TurnView(BaseModel):
    """The turn controller's current state, end-of-turn probability and hold, for display."""

    state: TurnState
    p_end: float | None
    hold_reason: HoldReason | None
    held_since_ts: float | None
