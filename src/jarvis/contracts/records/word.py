from pydantic import BaseModel


class Word(BaseModel):
    """One transcribed word with its wall-clock start and end."""

    text: str
    start_ts: float
    end_ts: float
