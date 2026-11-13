from pydantic import BaseModel


class Briefing(BaseModel):
    """One morning briefing: the facts of a night, written once per local day."""

    day: str
    text: str
    created_ts: float
    offered_ts: float | None = None
    read_ts: float | None = None
