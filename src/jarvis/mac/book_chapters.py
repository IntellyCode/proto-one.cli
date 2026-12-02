import asyncio
import hashlib
import math
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.contracts import WikiPage
from jarvis.mac.book_access import BookAccess
from jarvis.mac.book_notes import BookNotes
from jarvis.mac.book_pick import BookPick
from jarvis.mac.book_record import BookRecord
from jarvis.mac.books_library import BooksLibrary
from jarvis.mac.epub_book import EpubBook

PREFIX = "book:"
PDF_BLOCK = 10
LIBRARY_LIMIT = 200
HIGHLIGHT_LIMIT = 500


class BookChapters:
    """Offers chapters of the owner's Apple Books library as pages and reads them.

    A chapter has the id `book:<asset id>#<n>`: `n` is an EPUB's chapter number as
    `books_contents` lists it, and for a PDF the number, counted from 1, of its block of
    `PDF_BLOCK` pages. `candidates(exclude, limit, subject)` returns up to `limit` picks, one per
    book, from the readable EPUBs and PDFs of the library whose title, author or collection
    holds every word of `subject`, and whose files are on disk. Books with highlights come first,
    newest highlight first, then the books in progress in the library's order. A book offers its
    first chapter that `read` reports unread and `exclude` leaves out: the chapters of its
    highlights, newest first, then the chapter at its reading progress and the chapters after
    it. `page(book_id)` returns the chapter as a `WikiPage` of level `book` whose text ends at
    `guard` characters. `read` returns the read times of the ids it is given.
    """

    def __init__(
        self,
        access: BookAccess,
        library: BooksLibrary,
        notes: BookNotes,
        read: Callable[[list[str]], Awaitable[dict[str, float]]],
        guard: int,
    ):
        self._access = access
        self._library = library
        self._notes = notes
        self._read = read
        self._guard = guard

    async def candidates(
        self, exclude: set[str], limit: int, subject: str = ""
    ) -> list[BookPick]:
        """Returns up to `limit` unread chapters, one per book."""
        await self._access.allow(self._library.database)
        await self._access.allow(self._notes.database)
        records = await asyncio.to_thread(self._library.search, "", "", LIBRARY_LIMIT)
        found = await asyncio.to_thread(self._notes.highlights, "", "", HIGHLIGHT_LIMIT)
        marked: dict[str, list[int]] = {}
        for asset_id, chapter, *_ in found:
            chapters = marked.setdefault(asset_id, [])
            if chapter is not None and chapter not in chapters:
                chapters.append(chapter)
        words = subject.casefold().split()
        shelf = [
            record
            for record in records
            if record.kind in ("epub", "pdf")
            and not self._access.closed(record)
            and not self._access.online_only(record)
            and (record.asset_id in marked or 0 < record.progress < 1)
            and _matches(record, words)
        ]
        shelf.sort(key=lambda record: record.asset_id not in marked)
        picks: list[BookPick] = []
        for record in shelf:
            try:
                pick = await self._pick(record, marked.get(record.asset_id, []), exclude)
            except (ValueError, OSError) as error:
                logger.debug("Book {} offers no chapter: {}", record.asset_id, error)
                continue
            if pick is not None:
                picks.append(pick)
            if len(picks) == limit:
                break
        return picks

    async def page(self, book_id: str) -> WikiPage:
        """Returns the chapter `book_id` as a page; a chapter out of reach raises `ValueError`."""
        asset_id, _, number = book_id.removeprefix(PREFIX).rpartition("#")
        n = int(number)
        record = await self._access.record(asset_id)
        if closed := await self._access.closed_reply(record):
            raise ValueError(closed)
        book = await self._access.open(record)
        if isinstance(book, EpubBook):
            titles = await self._access.chapter_titles(record)
            place = titles.get(n) or f"chapter {n}"
            body = await asyncio.to_thread(book.chapter, n)
        else:
            count, _ = await asyncio.to_thread(book.contents)
            first, last = _pages(n, count)
            place = f"pages {first} to {last}"
            body = await asyncio.to_thread(book.pages, first, last)
        text = body[: self._guard]
        return WikiPage(
            path=book_id,
            section="books",
            level="book",
            title=f"«{record.title}», {place}",
            authors=[record.author] if record.author else [],
            year=None,
            tags=record.collections,
            links=[],
            sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            text=text,
        )

    async def _pick(
        self, record: BookRecord, marked: list[int], exclude: set[str]
    ) -> BookPick | None:
        ids = [_id(record, n) for n in marked] if record.kind == "epub" else []
        ids += await self._by_progress(record)
        ids = [i for i in dict.fromkeys(ids) if i not in exclude]
        read = await self._read(ids)
        unread = next((i for i in ids if i not in read), None)
        if unread is None:
            return None
        n = int(unread.rpartition("#")[2])
        if record.kind == "epub":
            titles = await self._access.chapter_titles(record)
            place = titles.get(n) or f"chapter {n}"
        else:
            place = "pages {} to {}".format(*_pages(n, math.inf))
        return BookPick(
            id=unread,
            title=record.title,
            author=record.author,
            place=place,
            progress=record.progress,
        )

    async def _by_progress(self, record: BookRecord) -> list[str]:
        book = await self._access.open(record)
        if isinstance(book, EpubBook):
            count = len(book.contents())
            start = min(count - 1, int(record.progress * count))
            return [_id(record, n) for n in range(start, count)]
        pages, _ = await asyncio.to_thread(book.contents)
        blocks = math.ceil(pages / PDF_BLOCK)
        start = min(blocks - 1, int(record.progress * blocks)) + 1
        return [_id(record, n) for n in range(start, blocks + 1)]


def _id(record: BookRecord, n: int) -> str:
    return f"{PREFIX}{record.asset_id}#{n}"


def _pages(n: int, count: float) -> tuple[int, int]:
    first = (n - 1) * PDF_BLOCK + 1
    return first, int(min(count, n * PDF_BLOCK))


def _matches(record: BookRecord, words: list[str]) -> bool:
    held = " ".join([record.title, record.author, *record.collections]).casefold()
    return all(word in held for word in words)
