from pydantic import BaseModel

from jarvis.contracts.literals import TurnState


class TurnView(BaseModel):
    """The turn controller's current state, for display."""

    state: TurnState
