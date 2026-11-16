from pydantic import BaseModel


class ToolOutcome(BaseModel):
    """The result of one tool call.

    `tool_use_id` names the call, `text` is the result's text and `is_error` marks a failed call.
    `agent` is the id of the sub-agent's launching call when a sub-agent made the call.
    """

    tool_use_id: str
    text: str
    is_error: bool
    agent: str | None = None
