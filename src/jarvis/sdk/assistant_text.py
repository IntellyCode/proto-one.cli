from pydantic import BaseModel


class AssistantText(BaseModel):
    """One complete assistant text block, emitted when partial messages are off.

    `agent` is the id of the sub-agent's launching call when a sub-agent wrote the text.
    """

    text: str
    agent: str | None = None
