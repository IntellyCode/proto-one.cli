from pydantic import BaseModel


class TrackState(BaseModel):
    """One voice track: its pooled unit embedding and its seconds of speech."""

    vector: list[float]
    seconds: float
