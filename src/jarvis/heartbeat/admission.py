from pydantic import BaseModel


class Admission(BaseModel):
    """The verdict of one heartbeat admission check and the seconds until the next check."""

    admit: bool
    reason: str
    next_check_s: float
