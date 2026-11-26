from typing import Any, Literal

from pydantic import BaseModel

from jarvis.contracts.literals import AgentSender


class AgentEntry(BaseModel):
    """One line of an agent's conversation.

    `kind` is `text` (an assistant text), `tool_call` (`tool` with its `arguments`), `tool_result`
    (the `text` of the call `call_id` made by `tool`; `is_error` marks a failed call) or `message`
    (a user message sent by `sender`). `parent` is the id of the launching call when a sub-agent
    of the agent produced the entry, and None for the agent's own thread.
    """

    ts: float
    kind: Literal["text", "tool_call", "tool_result", "message"]
    text: str = ""
    tool: str | None = None
    arguments: dict[str, Any] | None = None
    call_id: str = ""
    is_error: bool = False
    sender: AgentSender | None = None
    parent: str | None = None
