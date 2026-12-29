from typing import Any

from jarvis.lexicon import Lexicon
from jarvis.tools import Act, Tool
from jarvis.tools.reply import text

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
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding `lexicon_correct`."""
        return [
            Tool(
                "lexicon_correct",
                "Records the name or term the owner meant where you heard other words, so you "
                "hear it right from now on.",
                LEXICON_CORRECT_SCHEMA,
                Act.LOOK,
                self._correct,
            )
        ]

    async def _correct(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(await self._lexicon.correct_now(args["heard"], args["meant"]))
