from pydantic import BaseModel


class ThinkingDelta(BaseModel):
    """One streamed fragment of summarized thinking text."""

    text: str
