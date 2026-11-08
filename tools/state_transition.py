from pydantic import BaseModel


class StateTransition(BaseModel):
    """One change of the turn state machine, as logged by the app."""

    ts: float
    previous: str | None
    state: str
