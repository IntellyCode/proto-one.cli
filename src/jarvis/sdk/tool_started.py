from pydantic import BaseModel


class ToolStarted(BaseModel):
    """The opening of one tool-use block in a streamed reply, ahead of its input."""

    name: str
