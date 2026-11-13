import numpy as np

from jarvis.contracts import SignalLine
from jarvis.findings.finding_shelf import FindingShelf
from jarvis.findings.finding_store import FindingStore
from jarvis.memory.database import Database

NOW = 1_000.0
HALF_LIFE_S = 21 * 86_400
MIN_COSINE = 0.68
CLOSE = np.array([1.0, 0.0], dtype=np.float32)
FAR = np.array([0.0, 1.0], dtype=np.float32)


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


class RefusingEmbedder:
    """Raises when an embedding is requested."""

    async def query(self, text: str) -> np.ndarray:
        """Raises."""
        raise AssertionError("the empty shelf ran a query")

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Raises."""
        raise AssertionError("the empty shelf embedded a document")


class FakeTurns:
    """`TurnLog` stand-in naming the turns memory leaves out."""

    def __init__(self, *withheld: str) -> None:
        self.withheld_ids = set(withheld)

    async def withheld(self, turn_ids: list[str]) -> set[str]:
        """Returns the ids among `turn_ids` that memory leaves out."""
        return self.withheld_ids & set(turn_ids)


def shelf(
    store: FindingStore,
    embedder: FixedEmbedder | RefusingEmbedder,
    expire_s: float = HALF_LIFE_S,
    turns: FakeTurns | None = None,
) -> FindingShelf:
    return FindingShelf(
        store,
        embedder,
        turns or FakeTurns(),
        MIN_COSINE,
        expire_s,
        ago=lambda ts, now: "3 min ago",
        clock=lambda: NOW,
    )


async def test_keep_sets_the_expiry_from_the_half_life(database: Database):
    store = FindingStore(database)
    embedder = FixedEmbedder()
    embedder.vectors["the interest fades"] = CLOSE
    await shelf(store, embedder).keep("heartbeat", "H-1", "the interest fades")
    [(finding, _)] = await store.open(NOW)
    assert finding.expires_ts == NOW + HALF_LIFE_S


async def test_a_close_turn_carries_the_finding_once(database: Database):
    store = FindingStore(database)
    embedder = FixedEmbedder()
    embedder.vectors["the grant"] = CLOSE
    embedder.vectors["the grant drafts"] = CLOSE
    book = shelf(store, embedder)
    await book.keep("heartbeat", "H-1", "the grant")
    [line] = await book.lines("the grant drafts", "C-1")
    assert line == SignalLine(tag="BackgroundThought", label=None, text="the grant")
    assert await book.lines("the grant drafts", "C-1") == []


async def test_a_far_turn_carries_nothing(database: Database):
    store = FindingStore(database)
    embedder = FixedEmbedder()
    embedder.vectors["the grant"] = CLOSE
    embedder.vectors["the weather"] = FAR
    book = shelf(store, embedder)
    await book.keep("heartbeat", "H-1", "the grant")
    assert await book.lines("the weather", "C-1") == []


async def test_an_empty_shelf_skips_the_embedding(database: Database):
    book = shelf(FindingStore(database), RefusingEmbedder())
    assert await book.lines("the grant drafts", "C-1") == []


async def test_lines_are_background_thoughts_with_whole_text(database: Database):
    store = FindingStore(database)
    embedder = FixedEmbedder()
    text = "The page links two puzzles. " * 80
    embedder.vectors[text] = CLOSE
    embedder.vectors["the page"] = CLOSE
    book = shelf(store, embedder)
    await book.keep("thought", "R-1", text)
    [line] = await book.lines("the page", "C-1")
    assert line == SignalLine(tag="BackgroundThought", label=None, text=text)
    assert line.text == text


async def test_waiting_returns_and_surfaces_all(database: Database):
    store = FindingStore(database)
    embedder = FixedEmbedder()
    embedder.vectors["first"] = CLOSE
    embedder.vectors["second"] = CLOSE
    book = shelf(store, embedder)
    await book.keep("heartbeat", "H-1", "first")
    await book.keep("thought", "R-1", "second")
    found = await book.waiting("C-1")
    assert {finding.text for finding in found} == {"first", "second"}
    assert await book.waiting("C-1") == []


async def test_a_finding_from_a_withheld_turn_stays_off_the_shelf(database: Database):
    store = FindingStore(database)
    book = shelf(store, RefusingEmbedder(), turns=FakeTurns("T-1"))
    await book.keep("thought", "R-1", "the grant", turn_id="T-1")
    assert await store.open(NOW) == []


async def test_a_finding_from_a_kept_turn_waits(database: Database):
    store = FindingStore(database)
    embedder = FixedEmbedder()
    embedder.vectors["the grant"] = CLOSE
    book = shelf(store, embedder, turns=FakeTurns("T-2"))
    await book.keep("thought", "R-1", "the grant", turn_id="T-1")
    [(finding, _)] = await store.open(NOW)
    assert finding.source_ref == "R-1"
    assert finding.expires_ts == NOW + HALF_LIFE_S
