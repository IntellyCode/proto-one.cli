from typing import Any

from pydantic import BaseModel


class ToolCall(BaseModel):
    """One tool call the model issued, with its input and the id its result carries."""

    name: str
    input: dict[str, Any]
    id: str = ""
