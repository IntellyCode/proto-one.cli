from pydantic import BaseModel


class PredictionDraft(BaseModel):
    """What a heartbeat tick expects a page to say, written before reading it."""

    topic: str
    text: str
