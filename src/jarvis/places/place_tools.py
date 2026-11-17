from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.sdk.tool_reply import READ_ONLY, text

if TYPE_CHECKING:
    from jarvis.places.place_book import PlaceBook

REMEMBER_PLACE_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "The absolute path of the folder or file."},
        "what": {"type": "string", "description": "One line on what is there."},
    },
    "required": ["path", "what"],
}

FIND_PLACE_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": (
                "What you are looking for, in words, for example 'the grant application drafts'."
            ),
        }
    },
    "required": ["query"],
}


class PlaceTools:
    """The place tools: `remember_place` and `find_place` over a `PlaceBook`."""

    def __init__(self, places: "PlaceBook") -> None:
        self._places = places
        self.tools: list[SdkMcpTool[Any]] = [
            tool(
                "remember_place",
                "Remembers where something is, a folder or a file with one line on what is "
                "there, so you find it again next time.",
                REMEMBER_PLACE_SCHEMA,
            )(self._remember_place),
            tool(
                "find_place",
                "Searches the places you remembered for where something is. Each hit says when "
                "you last used it and whether it still exists.",
                FIND_PLACE_SCHEMA,
                READ_ONLY,
            )(self._find_place),
        ]

    async def _remember_place(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._places.remember(args["path"], args["what"]))

    async def _find_place(self, args: dict[str, Any]) -> dict[str, Any]:
        lines = await self._places.find(args["query"])
        return text(
            "\n".join(lines)
            if lines
            else "No remembered place matches; read the folder or start a task to look."
        )
