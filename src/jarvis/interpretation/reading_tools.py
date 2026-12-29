from pydantic import Field

from jarvis.tools import Act, Args, Tool
from jarvis.transcript.conversation_reader import ConversationReader

TIMES = "Local time as YYYY-MM-DD HH:MM; a date alone means its whole day."


class Read(Args):
    """The arguments of `read_conversation`."""

    start: str = Field(description=f"Where to read from. {TIMES}")
    end: str = Field(None, description=f"Where to stop. {TIMES} Left out: up to now.")
    only_his_words: bool = Field(
        False,
        description="False: the whole exchange, the owner's turns with the assistant's replies and "
        "the tools it used; this reads one day, or shows how the assistant answered. True: the "
        "owner's turns alone; this reads across weeks, since each page then covers much more of "
        "the record.",
    )


class Search(Args):
    """The arguments of `search_conversations`."""

    words: str = Field(min_length=1, description="The words every match holds.")
    start: str = Field(None, description=f"The earliest time to search. {TIMES}")
    end: str = Field(None, description=f"The time to search up to. {TIMES}")


class ReadingTools:
    """The tools `read_conversation` and `search_conversations` over the conversation record.

    Args:
        reader: The conversation record by time.
        owner: The owner's name, as the descriptions write it.
        name: The assistant's name.
    """

    def __init__(self, reader: ConversationReader, owner: str, name: str):
        self._reader = reader
        self._owner = owner
        self._name = name

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding the two tools."""
        absent = (
            f"Talk {self._owner} took off the record and turns {self._name} answered with "
            "silence are absent from the record."
        )
        return [
            Tool(
                "read_conversation",
                f"Returns what {self._owner} and {self._name} said from a time on, as dated "
                f"lines in order: each turn, a … where a reply was cut off, and a summary of the "
                f"tools {self._name} used; with only_his_words, his turns alone. Each answer is "
                f"one page of whole turns. Its last line "
                "is 'Goes on at <time>.', where that time is the start of the next page, or "
                f"'End of the record in this range.' {absent}",
                Read,
                Act.LOOK,
                self._read,
                reads=True,
            ),
            Tool(
                "search_conversations",
                "Returns the dated lines of the conversations and tool summaries that hold every "
                "one of the words, newest first; a word matches anywhere in a line, in any letter "
                "case. The last line counts the matches, or says how many more there are before "
                "a time: search again with that time as end. Read around a match with "
                f"read_conversation. {absent}",
                Search,
                Act.LOOK,
                self._search,
                reads=True,
            ),
        ]

    async def _read(self, args: Read) -> str:
        return await self._reader.read(args.start, args.end, args.only_his_words)

    async def _search(self, args: Search) -> str:
        return await self._reader.search(args.words, args.start, args.end)
