from pydantic import BaseModel


class Word(BaseModel):
    """One transcribed word with its wall-clock start and end and its token confidence."""

    text: str
    start_ts: float
    end_ts: float
    confidence: float = 1.0
