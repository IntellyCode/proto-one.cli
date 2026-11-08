from pydantic import BaseModel


class SendMark(BaseModel):
    """The clock at which one scripted turn was written to the terminal."""

    index: int
    mono: float
    ts: float
