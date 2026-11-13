from typing import Any

import numpy as np

from jarvis.findings.finding_shelf import FindingShelf
from jarvis.findings.finding_store import FindingStore
from jarvis.findings.finding_tools import FindingTools
from jarvis.memory.database import Database

NOW = 1_000.0
VECTOR = np.array([1.0, 0.0], dtype=np.float32)


class FixedEmbedder:
    """Returns one fixed vector for every text."""

    async def query(self, text: str) -> np.ndarray:
        """Returns the fixed vector."""
        return VECTOR

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Returns the fixed vector once per text."""
        return np.stack([VECTOR for _ in texts])


class NoTurns:
    """`TurnLog` stand-in that leaves every turn in."""

    async def withheld(self, turn_ids: list[str]) -> set[str]:
        """Returns an empty set."""
        return set()


def shelf(database: Database) -> FindingShelf:
    return FindingShelf(
        FindingStore(database),
        FixedEmbedder(),
        NoTurns(),
        0.68,
        21 * 86_400,
        ago=lambda ts, now: "3 min ago",
        clock=lambda: NOW,
    )


def handler(book: FindingShelf):
    return next(
        tool.handler
        for tool in FindingTools(book, lambda ts, now: "3 min ago").tools
        if tool.name == "waiting_thoughts"
    )


def text(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_waiting_thoughts_says_when_nothing_waits(database: Database):
    result = await handler(shelf(database))({})
    assert text(result) == "Nothing waits on your mind right now."


async def test_waiting_thoughts_names_each_finding_and_where_it_came_from(database: Database):
    book = shelf(database)
    await book.keep("heartbeat", "H-1", "The page links two puzzles.")
    await book.keep("thought", "R-1", "The talk turns to memory.")
    result = await handler(book)({})
    assert set(text(result).splitlines()) == {
        "The page links two puzzles. (from your reading, 3 min ago)",
        "The talk turns to memory. (from your own reflection, 3 min ago)",
    }
