from pydantic import BaseModel


class Token(BaseModel):
    """One raw Parakeet token with its wall-clock span and greedy entropy confidence (0..1)."""

    text: str
    start_ts: float
    end_ts: float
    confidence: float
