from pydantic import BaseModel


class TextDelta(BaseModel):
    """One streamed fragment of assistant text."""

    text: str
