from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.sdk.tool_reply import text

DESCRIPTION = (
    "Puts a question to Jarvis, who holds the conversation, the owner's preferences and how "
    "this task fits his other work, and who reaches the owner for what only he can settle. Call "
    "it for an answer that needs what Jarvis or the owner holds, and before every act that "
    "cannot be undone or leaves the machine. blocking=false returns at once and the task "
    "continues on the reversible default; blocking=true waits for the answer."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "question": {"type": "string", "description": "The question, with the context it needs."},
        "blocking": {
            "type": "boolean",
            "description": "True waits for the answer; false continues on the default.",
        },
        "default": {
            "type": "string",
            "description": "The reversible choice the task continues on without an answer.",
        },
    },
    "required": ["question", "blocking", "default"],
}


class EscalateTool:
    """The `escalate` tool of one agent.

    A call runs `ask(agent_id, question, blocking, default)` and replies with the text it returns.
    """

    def __init__(self, agent_id: str, ask: Callable[[str, str, bool, str], Awaitable[str]]):
        self._agent_id = agent_id
        self._ask = ask
        self.definition: SdkMcpTool[Any] = tool("escalate", DESCRIPTION, SCHEMA)(self._escalate)

    async def _escalate(self, args: dict[str, Any]) -> dict[str, Any]:
        reply = await self._ask(
            self._agent_id, args["question"], bool(args["blocking"]), args["default"]
        )
        return text(reply)
