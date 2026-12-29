from typing import Any

from jarvis.lexicon import Lexicon
from jarvis.personality.owner_name import OwnerName
from jarvis.tools import Act, Tool
from jarvis.tools.reply import text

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

    The name goes to `OwnerName.learn` and to the lexicon, which hears it from the next
    transcript. Prompts read the label when a session opens, so the name reaches them from the
    next session, after a reload or a handover.
    """

    def __init__(self, owner: OwnerName, lexicon: Lexicon) -> None:
        self._owner = owner
        self._lexicon = lexicon

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding `owner_name`."""
        return [
            Tool(
                "owner_name",
                "Records the owner's name, when he introduces himself or tells you what to "
                "call him.",
                OWNER_NAME_SCHEMA,
                Act.LOOK,
                self._learn,
            )
        ]

    async def _learn(self, args: dict[str, Any]) -> dict[str, Any]:
        name = args["name"].strip()
        await self._owner.learn(name)
        await self._lexicon.add_name(name)
        return text(f"Saved: the owner is {name}. The name holds from the next session.")
