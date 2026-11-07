from typing import Any

from pydantic import BaseModel


class ToolCall(BaseModel):
    """One tool call the model issued, with its input."""

    name: str
    input: dict[str, Any]
