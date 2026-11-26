from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.lexicon import Lexicon
from jarvis.sdk.tool_reply import text

LEXICON_CORRECT_SCHEMA = {
    "type": "object",
    "properties": {
        "heard": {
            "type": "string",
            "description": "The words as you heard them, for example 'nation'.",
        },
        "meant": {
            "type": "string",
            "description": "The name or term meant, spelled right, for example 'Knightian'.",
        },
    },
    "required": ["heard", "meant"],
}


class LexiconTools:
    """The tool `lexicon_correct`, which teaches the transcript a word.

    The owner's correction of a misheard name or term becomes a lexicon entry: `meant` is a term
    and `heard` an alias of it, and every later transcript carries `meant` where it sounded like
    `heard`.
    """

    def __init__(self, lexicon: Lexicon) -> None:
        self._lexicon = lexicon

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding `lexicon_correct`."""
        return [
            tool(
                "lexicon_correct",
                "Records the name or term the owner meant where you heard other words, as in "
                'heard "nation" and meant "Knightian", so you hear it right from now on.',
                LEXICON_CORRECT_SCHEMA,
            )(self._correct)
        ]

    async def _correct(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._lexicon.correct_now(args["heard"], args["meant"]))
