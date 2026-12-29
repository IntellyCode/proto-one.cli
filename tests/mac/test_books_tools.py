from pathlib import Path
from typing import Any

import Quartz

from jarvis.mac.books.book_record import BookRecord
from jarvis.mac.books.books_tools import BooksTools
from tests.fakes.served import served

CONTAINER = (
    '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="content.opf"/></rootfiles></container>'
)
OPF = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf"><manifest>
<item id="nav" href="nav.xhtml" properties="nav"/><item id="c1" href="one.xhtml"/>
</manifest><spine><itemref idref="c1"/></spine></package>"""
NAV = (
    '<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><a href="one.xhtml">Rule 8</a></nav>'
    "</body></html>"
)
CHAPTER = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>{}</p></body></html>'


def write_epub(path: Path) -> Path:
    """Writes a one-chapter EPUB folder whose chapter holds 100 characters."""
    for name, body in {
        "META-INF/container.xml": CONTAINER,
        "content.opf": OPF,
        "nav.xhtml": NAV,
        "one.xhtml": CHAPTER.format("x" * 100),
    }.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(body)
    return path


def record(**changes) -> BookRecord:
    """Returns a readable local EPUB record with `changes` applied."""
    values = {
        "asset_id": "B1",
        "title": "Rules",
        "author": "J. P.",
        "kind": "epub",
        "path": "",
        "collections": ["Books"],
        "progress": 0.58,
        "finished": False,
        "store_bought": False,
    }
    return BookRecord(**{**values, **changes})


class FakeLibrary:
    """Stand-in for `BooksLibrary` over a fixed list of records."""

    def __init__(self, records: list[BookRecord]):
        self._records = {item.asset_id: item for item in records}

    def database(self) -> Path:
        """Returns a database path."""
        return Path("/books/BKLibrary-1.sqlite")

    def search(self, query: str, collection: str, limit: int) -> list[BookRecord]:
        """Returns the first `limit` records."""
        return list(self._records.values())[:limit]

    def book(self, asset_id: str) -> BookRecord | None:
        """Returns the record `asset_id`, or None."""
        return self._records.get(asset_id)


class FakeNotes:
    """Stand-in for `BookNotes` with one highlight in chapter 0 of B1."""

    def database(self) -> Path:
        """Returns a database path."""
        return Path("/books/AEAnnotation_1_local.sqlite")

    def highlights(self, asset_id: str, query: str, limit: int) -> list[tuple]:
        """Returns the one highlight."""
        return [("B1", 0, 1_000_040_000.0, "a line", "my note")]

    def count(self, asset_id: str) -> int:
        """Returns three."""
        return 3


class FakeFile:
    """Stand-in for `BookFile` whose files are all local."""

    async def local(self, path: Path, title: str):
        """Returns at once."""
        return None

    def online_only(self, path: Path) -> bool:
        """Returns False: every file is on disk."""
        return False


def readable(path: str) -> str | None:
    """Returns None: every path is readable."""
    return None


def tools(records: list[BookRecord], guard: int = 40000) -> dict[str, Any]:
    """Returns the Books tools by name over `records`."""
    built = BooksTools(FakeLibrary(records), FakeNotes(), FakeFile(), Quartz, readable, guard)
    return {definition.name: definition.handler for definition in served(built.tools())}


def reply(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_search_lists_each_book_on_one_line(tmp_path: Path):
    book = record(path=str(write_epub(tmp_path / "Rules.epub")))
    found = reply(await tools([book])["books_search"]({}))
    assert found == "B1 | Rules — J. P. | epub | 58% read | Books | readable"


async def test_a_store_bought_book_answers_with_metadata_progress_and_highlights():
    store = record(asset_id="915", store_bought=True)
    answer = reply(await tools([store])["books_read"]({"asset_id": "915", "chapter": 0}))
    assert answer.startswith("«Rules» is a store-bought book with Apple's FairPlay protection")
    assert "58% read" in answer and answer.endswith("It holds 3 highlights.")


async def test_a_chapter_ends_at_the_cap_with_the_offset_that_continues(tmp_path: Path):
    book = record(path=str(write_epub(tmp_path / "Rules.epub")))
    read = tools([book], guard=60)["books_read"]
    first = reply(await read({"asset_id": "B1", "chapter": 0}))
    assert first == f"«Rules», chapter 0:\n\n{'x' * 60}\n[40 more characters; offset=60 continues]"
    rest = reply(await read({"asset_id": "B1", "chapter": 0, "offset": 60}))
    assert rest == f"«Rules», chapter 0:\n\n{'x' * 40}"


async def test_highlights_of_a_book_name_their_chapter(tmp_path: Path):
    book = record(path=str(write_epub(tmp_path / "Rules.epub")))
    found = reply(await tools([book])["books_highlights"]({"asset_id": "B1"}))
    assert found == "Rule 8 | 2001-09-09 | «a line»\n  Note: my note"
