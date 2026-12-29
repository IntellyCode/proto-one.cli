from collections.abc import Awaitable, Callable
from typing import Any

from jarvis.tools import Act, Tool
from jarvis.tools.reply import text

DESCRIPTION = (
    "Puts a question to the session that gave you the work, which holds the conversation, the "
    "owner's preferences and how this task fits his other work, and which reaches the owner for "
    "what only he can settle. blocking=false returns at once and the task continues on the "
    "reversible default; with blocking=true you end your turn and the answer reaches you as a "
    "message."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "question": {"type": "string", "description": "The question, with the context it needs."},
        "blocking": {
            "type": "boolean",
            "description": "True ends your turn until the answer; false continues on the default.",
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
        self.definition = Tool(
            "escalate", DESCRIPTION, SCHEMA, Act.LOOK, self._escalate, agents=True
        )

    async def _escalate(self, args: dict[str, Any]) -> dict[str, Any]:
        reply = await self._ask(
            self._agent_id, args["question"], bool(args["blocking"]), args["default"]
        )
        return text(reply)
