from pathlib import Path

import pytest

from jarvis.mac.book_access import BookAccess
from jarvis.mac.book_chapters import BookChapters
from jarvis.mac.book_record import BookRecord
from tests.mac.test_books_tools import FakeFile, FakeLibrary, readable, record, write_epub


class Notes:
    """`BookNotes` stand-in with highlights of B1 in chapter 0."""

    def database(self) -> Path:
        """Returns a database path."""
        return Path("/books/AEAnnotation_1_local.sqlite")

    def highlights(self, asset_id: str, query: str, limit: int) -> list[tuple]:
        """Returns the one highlight."""
        return [("B1", 0, 1_000_040_000.0, "a line", "")]

    def count(self, asset_id: str) -> int:
        """Returns one."""
        return 1


def shelf(tmp_path: Path) -> list[BookRecord]:
    epub = write_epub(tmp_path / "one.epub")
    return [
        record(asset_id="B2", title="Plain", path=str(write_epub(tmp_path / "two.epub"))),
        record(asset_id="B1", title="Rules", path=str(epub), progress=0.1),
        record(asset_id="B3", title="Store", store_bought=True, path=str(epub)),
        record(asset_id="B4", title="Fresh", progress=0.0, path=str(epub)),
        record(asset_id="B5", title="Sound", kind="audiobook"),
    ]


def build(tmp_path: Path, reads: dict[str, float] | None = None, guard: int = 40000):
    library = FakeLibrary(shelf(tmp_path))
    notes = Notes()
    access = BookAccess(library, notes, FakeFile(), None, readable)

    async def read(ids: list[str]) -> dict[str, float]:
        return {i: t for i, t in (reads or {}).items() if i in ids}

    return BookChapters(access, library, notes, read, guard)


async def test_books_with_highlights_come_first_and_the_rest_are_books_in_progress(tmp_path):
    picks = await build(tmp_path).candidates(set(), 10)
    assert [pick.id for pick in picks] == ["book:B1#0", "book:B2#0"]
    assert (picks[0].title, picks[0].place) == ("Rules", "Rule 8")


async def test_a_read_or_excluded_chapter_leaves_its_book_without_an_offer(tmp_path):
    chapters = build(tmp_path, reads={"book:B1#0": 1.0})
    assert [pick.id for pick in await chapters.candidates({"book:B2#0"}, 10)] == []


async def test_the_subject_names_the_books_offered(tmp_path):
    picks = await build(tmp_path).candidates(set(), 10, "plain")
    assert [pick.id for pick in picks] == ["book:B2#0"]


async def test_the_limit_bounds_the_offers(tmp_path):
    assert len(await build(tmp_path).candidates(set(), 1)) == 1


async def test_a_chapter_becomes_a_book_page_that_ends_at_the_guard(tmp_path):
    page = await build(tmp_path, guard=30).page("book:B1#0")
    assert (page.path, page.section, page.level) == ("book:B1#0", "books", "book")
    assert page.title == "«Rules», Rule 8"
    assert page.authors == ["J. P."]
    assert page.text == "x" * 30
    other = await build(tmp_path, guard=40).page("book:B1#0")
    assert other.sha256 != page.sha256


async def test_a_closed_book_raises_its_reason(tmp_path):
    with pytest.raises(ValueError, match="FairPlay"):
        await build(tmp_path).page("book:B3#0")


async def test_an_online_only_book_is_not_offered(tmp_path):
    class Online(FakeFile):
        def online_only(self, path: Path) -> bool:
            return path.name == "one.epub"

    library = FakeLibrary(shelf(tmp_path))
    access = BookAccess(library, Notes(), Online(), None, readable)

    async def read(ids: list[str]) -> dict[str, float]:
        return {}

    chapters = BookChapters(access, library, Notes(), read, 40000)
    assert [pick.id for pick in await chapters.candidates(set(), 10)] == ["book:B2#0"]
