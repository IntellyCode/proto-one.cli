from collections import deque
from pathlib import Path
from types import SimpleNamespace

from jarvis.heartbeat.curiosity import Curiosity


class WikiPages:
    """`WikiPicker` stand-in that serves pages and records its calls."""

    def __init__(self, *pages: str):
        self._pages = [Path(page) for page in pages]
        self.calls: list[frozenset[str]] = []
        self.remembered: list[Path] = []

    async def next_page(self, exclude: frozenset[str] = frozenset()) -> Path | None:
        """Returns the first page outside `exclude`, recording the call."""
        self.calls.append(exclude)
        return next((page for page in self._pages if page.as_posix() not in exclude), None)

    async def remember(self, page: Path) -> None:
        """Records the page whose digest it stores."""
        self.remembered.append(page)


class Documents:
    """`DocumentPicker` stand-in that serves the given answers in order."""

    def __init__(self, *answers: str | None):
        self._answers = deque(answers)
        self.calls: list[tuple[str | None, set[str]]] = []

    async def next_document(self, subject: str | None, exclude: set[str]) -> Path | None:
        """Returns the next queued answer, recording the call."""
        self.calls.append((subject, set(exclude)))
        answer = self._answers.popleft() if self._answers else None
        return None if answer is None else Path(answer)


class Subjects:
    """`IntentionStore` stand-in whose curiosity list is newest first."""

    def __init__(self, *texts: str):
        self._texts = texts

    async def curiosity(self) -> list[SimpleNamespace]:
        """Returns the subjects of the open curiosity intentions."""
        return [SimpleNamespace(text=text) for text in self._texts]


async def test_a_paused_switch_returns_no_reads():
    wikis = WikiPages("wiki/a.md")
    documents = Documents("notes/a.md")
    curiosity = Curiosity(wikis, documents, Subjects(), lambda: True, 0.0, 0)
    assert await curiosity.next_reads(1) == []
    assert wikis.calls == []
    assert documents.calls == []


async def test_an_open_curiosity_intention_directs_every_read():
    documents = Documents("papers/a.md", "papers/b.md")
    curiosity = Curiosity(
        WikiPages("wiki/a.md"), documents, Subjects("newest", "older"), lambda: False, 0.0, 0
    )
    assert await curiosity.next_reads(2) == [Path("papers/a.md"), Path("papers/b.md")]
    assert [subject for subject, _ in documents.calls] == ["newest", "newest"]


async def test_a_directed_read_without_a_document_falls_back_to_the_undirected_order():
    documents = Documents(None)
    curiosity = Curiosity(
        WikiPages("wiki/a.md"), documents, Subjects("urns"), lambda: False, 0.0, 0
    )
    assert await curiosity.next_reads(1) == [Path("wiki/a.md")]
    assert documents.calls == [("urns", set())]


async def test_a_draw_below_the_share_offers_documents_first():
    documents = Documents("notes/a.md")
    wikis = WikiPages("wiki/a.md")
    curiosity = Curiosity(wikis, documents, Subjects(), lambda: False, 1.0, 0)
    assert await curiosity.next_reads(1) == [Path("notes/a.md")]
    assert documents.calls == [(None, set())]
    assert wikis.calls == []


async def test_a_draw_at_the_share_offers_wiki_pages_first():
    documents = Documents("notes/a.md")
    wikis = WikiPages("wiki/a.md")
    curiosity = Curiosity(wikis, documents, Subjects(), lambda: False, 0.0, 0)
    assert await curiosity.next_reads(1) == [Path("wiki/a.md")]
    assert wikis.calls == [frozenset()]
    assert documents.calls == []


async def test_count_reads_are_distinct():
    wikis = WikiPages("a.md", "b.md", "c.md")
    curiosity = Curiosity(wikis, Documents(), Subjects(), lambda: False, 0.0, 0)
    assert await curiosity.next_reads(3) == [Path("a.md"), Path("b.md"), Path("c.md")]
    assert wikis.calls[1] == frozenset({"a.md"})
    assert wikis.calls[2] == frozenset({"a.md", "b.md"})


async def test_remember_stores_the_digest_of_a_wiki_page_alone():
    wikis = WikiPages("a.md")
    curiosity = Curiosity(wikis, Documents("notes/a.md"), Subjects(), lambda: False, 0.0, 0)
    [page] = await curiosity.next_reads(1)
    await curiosity.remember(page)
    await curiosity.remember(Path("notes/a.md"))
    assert wikis.remembered == [Path("a.md")]
