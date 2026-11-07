from pydantic import BaseModel


class AssistantText(BaseModel):
    """One complete assistant text block, emitted when partial messages are off."""

    text: str
