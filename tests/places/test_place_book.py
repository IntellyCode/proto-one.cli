import asyncio
from pathlib import Path

import numpy as np
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import PlaceNote, TaskRequest, WorkerEvent
from jarvis.memory.database import Database
from jarvis.places.place_book import SURVEY_DONE, SURVEY_QUESTION, PlaceBook
from jarvis.places.place_store import PlaceStore


class FixedEmbedder:
    """Returns the vector registered for each text."""

    def __init__(self) -> None:
        self.vectors: dict[str, np.ndarray] = {}

    async def query(self, text: str) -> np.ndarray:
        """Returns the vector registered for `text`."""
        return self.vectors[text]

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Returns the vectors registered for `texts`, one row each."""
        return np.stack([self.vectors[text] for text in texts])


class OneFailingEmbedder(FixedEmbedder):
    """Raises for one text and returns the registered vector for the rest."""

    def __init__(self, failing: str) -> None:
        super().__init__()
        self._failing = failing

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Raises `RuntimeError` for the failing text, returns the other vectors."""
        if self._failing in texts:
            raise RuntimeError("the embedder is down")
        return await super().documents(texts)


def book(
    database: Database, embedder: FixedEmbedder, root: Path, bus: EventBus | None = None
) -> PlaceBook:
    return PlaceBook(
        PlaceStore(database),
        embedder,
        EventBus(asyncio.get_running_loop()) if bus is None else bus,
        root,
        [],
        lambda ts, now: "2 min ago",
    )


def event(status: str, places: list[PlaceNote]) -> WorkerEvent:
    return WorkerEvent(
        ts=1_000.0,
        task_id="K-1",
        conversation_id="C-1",
        origin_turn_id="T-1",
        kind="research",
        status=status,
        effort="low",
        summary="done",
        speech=None,
        detail=None,
        sources=[],
        priority=3,
        cost_usd=None,
        error=None,
        started_by="reflection",
        places=places,
    )


async def test_find_ranks_a_word_match_first(database: Database, tmp_path: Path):
    papers = tmp_path / "grant"
    papers.mkdir()
    notes = tmp_path / "notes"
    notes.mkdir()
    embedder = FixedEmbedder()
    query = "the grant application drafts"
    embedder.vectors[query] = np.array([1.0, 0.0], dtype=np.float32)
    embedder.vectors[f"{papers} {query}"] = np.array([0.0, 1.0], dtype=np.float32)
    embedder.vectors[f"{notes} misc"] = np.array([0.6, 0.8], dtype=np.float32)
    places = book(database, embedder, tmp_path)
    await places.remember(str(papers), query)
    await places.remember(str(notes), "misc")
    lines = await places.find(query)
    assert lines[0].startswith(str(papers))


async def test_find_marks_a_missing_path_stale_and_says_so(
    database: Database, tmp_path: Path
):
    papers = tmp_path / "papers"
    papers.mkdir()
    embedder = FixedEmbedder()
    embedder.vectors["papers"] = np.array([1.0, 0.0], dtype=np.float32)
    embedder.vectors[f"{papers} the papers folder"] = np.array([1.0, 0.0], dtype=np.float32)
    places = book(database, embedder, tmp_path)
    await places.remember(str(papers), "the papers folder")
    papers.rmdir()
    [line] = await places.find("papers")
    assert line.endswith("| missing on disk")
    [(place, _)] = await PlaceStore(database).all()
    assert place.stale_ts is not None


async def test_a_path_that_returns_reads_present_again(database: Database, tmp_path: Path):
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    embedder = FixedEmbedder()
    embedder.vectors["drafts"] = np.array([1.0, 0.0], dtype=np.float32)
    embedder.vectors[f"{drafts} grant drafts"] = np.array([1.0, 0.0], dtype=np.float32)
    places = book(database, embedder, tmp_path)
    await places.remember(str(drafts), "grant drafts")
    drafts.rmdir()
    [line] = await places.find("drafts")
    assert line.endswith("| missing on disk")
    drafts.mkdir()
    [line] = await places.find("drafts")
    assert "missing on disk" not in line
    [(place, _)] = await PlaceStore(database).all()
    assert place.stale_ts is None


async def test_remember_refuses_a_path_outside_the_root(database: Database, tmp_path: Path):
    outside = tmp_path.parent / "elsewhere"
    places = book(database, FixedEmbedder(), tmp_path)
    assert await places.remember(str(outside), "x") == f"{outside} lies outside your folder."


async def test_remember_refuses_a_relative_path(database: Database, tmp_path: Path):
    places = book(database, FixedEmbedder(), tmp_path)
    assert await places.remember("papers", "x") == (
        "papers is a relative path; give the full path from /."
    )


async def test_follow_stores_the_places_of_a_done_event(database: Database, tmp_path: Path):
    papers = tmp_path / "papers"
    papers.mkdir()
    embedder = FixedEmbedder()
    embedder.vectors[f"{papers} the papers folder"] = np.array([1.0, 0.0], dtype=np.float32)
    bus = EventBus(asyncio.get_running_loop())
    places = book(database, embedder, tmp_path, bus)
    follower = asyncio.create_task(places.follow())
    await asyncio.sleep(0)
    bus.publish(event("done", [PlaceNote(path=str(papers), what="the papers folder")]))
    try:
        await asyncio.wait_for(_wait_for_a_place(database), 1)
    finally:
        follower.cancel()
    [(place, _)] = await PlaceStore(database).all()
    assert place.path == str(papers)
    assert place.what == "the papers folder"


async def test_follow_logs_a_failing_place_and_stores_the_next(
    database: Database, tmp_path: Path
):
    first = tmp_path / "first"
    first.mkdir()
    second = tmp_path / "second"
    second.mkdir()
    embedder = OneFailingEmbedder(f"{first} the first folder")
    embedder.vectors[f"{second} the second folder"] = np.array([1.0, 0.0], dtype=np.float32)
    bus = EventBus(asyncio.get_running_loop())
    places = book(database, embedder, tmp_path, bus)
    follower = asyncio.create_task(places.follow())
    await asyncio.sleep(0)
    logged: list[str] = []
    sink = logger.add(lambda message: logged.append(str(message)), level="INFO")
    try:
        bus.publish(
            event(
                "done",
                [
                    PlaceNote(path=str(first), what="the first folder"),
                    PlaceNote(path=str(second), what="the second folder"),
                ],
            )
        )
        for _ in range(50):
            if await PlaceStore(database).count() == 1:
                break
            await asyncio.sleep(0)
        assert await PlaceStore(database).count() == 1
        assert not follower.done()
    finally:
        logger.remove(sink)
        follower.cancel()
    assert any("failed to store" in line for line in logged)


async def test_survey_starts_only_when_the_store_is_empty(
    database: Database, tmp_path: Path
):
    submitted: list[TaskRequest] = []

    async def submit(request: TaskRequest):
        submitted.append(request)

    places = book(database, FixedEmbedder(), tmp_path)
    await places.survey_if_empty(submit)
    assert len(submitted) == 1
    assert submitted[0].question == SURVEY_QUESTION
    assert submitted[0].done_when == SURVEY_DONE
    assert submitted[0].writes == []
    assert submitted[0].started_by == "reflection"
    await PlaceStore(database).put(
        str(tmp_path), "the root", np.zeros(2, dtype=np.float32), 1.0
    )
    await places.survey_if_empty(submit)
    assert len(submitted) == 1


async def test_brief_lines_are_context_lines(database: Database, tmp_path: Path):
    papers = tmp_path / "papers"
    papers.mkdir()
    embedder = FixedEmbedder()
    embedder.vectors["papers"] = np.array([1.0, 0.0], dtype=np.float32)
    embedder.vectors[f"{papers} the papers folder"] = np.array([1.0, 0.0], dtype=np.float32)
    places = book(database, embedder, tmp_path)
    await places.remember(str(papers), "the papers folder")
    [line] = await places.brief("papers")
    assert line == (
        f"[Context]: Place: {papers} | the papers folder | used 2 min ago | 1 uses"
    )


async def test_brief_checks_the_disk(database: Database, tmp_path: Path):
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    embedder = FixedEmbedder()
    embedder.vectors["drafts"] = np.array([1.0, 0.0], dtype=np.float32)
    embedder.vectors[f"{drafts} grant drafts"] = np.array([1.0, 0.0], dtype=np.float32)
    places = book(database, embedder, tmp_path)
    await places.remember(str(drafts), "grant drafts")
    drafts.rmdir()
    [line] = await places.brief("drafts")
    assert line.endswith("| missing on disk")
    drafts.mkdir()
    [line] = await places.brief("drafts")
    assert "missing on disk" not in line
    [(place, _)] = await PlaceStore(database).all()
    assert place.uses == 1


async def _wait_for_a_place(database: Database) -> None:
    async with asyncio.timeout(1.0):
        while await PlaceStore(database).count() == 0:
            await asyncio.sleep(0)
