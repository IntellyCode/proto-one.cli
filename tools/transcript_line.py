from pydantic import BaseModel


class TranscriptLine(BaseModel):
    """One line of the terminal output, with its monotonic and wall arrival times."""

    t: float
    ts: float
    text: str
