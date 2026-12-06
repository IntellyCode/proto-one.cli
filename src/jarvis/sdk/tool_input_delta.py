from pydantic import BaseModel


class ToolInputDelta(BaseModel):
    """One streamed fragment of the JSON input of the tool-use block `tool_use_id` named `name`."""

    name: str
    tool_use_id: str
    partial_json: str
