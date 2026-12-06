from pydantic import BaseModel


class ToolStarted(BaseModel):
    """The opening of one tool-use block in a streamed reply, ahead of its input.

    `tool_use_id` is the id the call's result carries.
    """

    name: str
    tool_use_id: str = ""
