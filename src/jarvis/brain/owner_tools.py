from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.personality.owner_name import OwnerName
from jarvis.sdk.tool_reply import text

OWNER_NAME_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {
            "type": "string",
            "description": "The name the owner gave, spelled as he said it, for example 'Tavros'.",
        },
    },
    "required": ["name"],
}


class OwnerTools:
    """The tool `owner_name`, which records what Jarvis calls the owner.

    The name goes to the owner's person row through `OwnerName.learn`. Prompts read the label
    when a session opens, so the name takes hold from the next session, after a reload or a
    handover.
    """

    def __init__(self, owner: OwnerName) -> None:
        self._owner = owner

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding `owner_name`."""
        return [
            tool(
                "owner_name",
                "Records the owner's name, when he introduces himself or tells you what to "
                "call him.",
                OWNER_NAME_SCHEMA,
            )(self._learn)
        ]

    async def _learn(self, args: dict[str, Any]) -> dict[str, Any]:
        name = args["name"].strip()
        await self._owner.learn(name)
        return text(f"Saved: the owner is {name}. The name holds from the next session.")
