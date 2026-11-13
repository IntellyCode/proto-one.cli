import asyncio
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.bus import EventBus
from jarvis.memory.database import Database
from jarvis.places.place_book import PlaceBook
from jarvis.places.place_store import PlaceStore
from jarvis.places.place_tools import PlaceTools


class UnitEmbedder:
    """Returns one fixed unit vector for every text."""

    async def query(self, text: str) -> np.ndarray:
        """Returns the fixed unit vector."""
        return np.array([1.0, 0.0], dtype=np.float32)

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Returns the fixed unit vector once per text."""
        return np.stack([np.array([1.0, 0.0], dtype=np.float32) for _ in texts])


def book(database: Database, root: Path) -> PlaceBook:
    return PlaceBook(
        PlaceStore(database),
        UnitEmbedder(),
        EventBus(asyncio.get_running_loop()),
        root,
        [],
        lambda ts, now: "2 min ago",
    )


def handler(places: PlaceBook, name: str):
    return next(tool.handler for tool in PlaceTools(places).tools if tool.name == name)


def text(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_remember_place_stores_the_place(database: Database, tmp_path: Path):
    papers = tmp_path / "papers"
    papers.mkdir()
    places = book(database, tmp_path)
    result = await handler(places, "remember_place")({"path": str(papers), "what": "papers"})
    assert text(result) == f"Remembered {papers}."


async def test_remember_place_says_when_the_path_is_missing(database: Database, tmp_path: Path):
    missing = tmp_path / "missing"
    places = book(database, tmp_path)
    result = await handler(places, "remember_place")({"path": str(missing), "what": "x"})
    assert text(result) == f"{missing} is missing from the disk."


async def test_remember_place_says_when_the_path_is_outside(database: Database, tmp_path: Path):
    outside = tmp_path.parent / "elsewhere"
    places = book(database, tmp_path)
    result = await handler(places, "remember_place")({"path": str(outside), "what": "x"})
    assert text(result) == f"{outside} lies outside your folder."


async def test_remember_place_says_when_the_path_is_relative(database: Database, tmp_path: Path):
    places = book(database, tmp_path)
    result = await handler(places, "remember_place")({"path": "papers", "what": "x"})
    assert text(result) == "papers is a relative path; give the full path from /."


async def test_find_place_says_when_nothing_matches(database: Database, tmp_path: Path):
    places = book(database, tmp_path)
    result = await handler(places, "find_place")({"query": "the grant drafts"})
    assert text(result) == (
        "No remembered place matches; read the folder or start a task to look."
    )


async def test_find_place_returns_the_lines(database: Database, tmp_path: Path):
    papers = tmp_path / "papers"
    papers.mkdir()
    places = book(database, tmp_path)
    await handler(places, "remember_place")({"path": str(papers), "what": "the papers folder"})
    result = await handler(places, "find_place")({"query": "papers"})
    assert text(result) == f"{papers} | the papers folder | used 2 min ago | 2 uses"
