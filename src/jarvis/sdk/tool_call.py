from typing import Any

from pydantic import BaseModel


class ToolCall(BaseModel):
    """One tool call the model issued, with its input and the id its result carries.

    `agent` is the id of the sub-agent's launching call when a sub-agent issued the call.
    """

    name: str
    input: dict[str, Any]
    id: str = ""
    agent: str | None = None
