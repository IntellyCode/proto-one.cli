import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from jarvis.mac.book_file import BookFile
from jarvis.mac.book_notes import BookNotes
from jarvis.mac.book_record import BookRecord
from jarvis.mac.books_library import BooksLibrary
from jarvis.mac.epub_book import EpubBook
from jarvis.mac.pdf_book import PdfBook

CLOSED = (
    "«{title}» is a store-bought book with Apple's FairPlay protection; its title, author, "
    "reading progress and highlights are what I read. {line}. It holds {count} highlights."
)
UNKNOWN = "Books holds no book with the id {asset_id}; books_search lists the books with their ids."


class BookAccess:
    """The rules for opening one book of the owner's Apple Books library.

    `record(asset_id)` returns the library's record, raising `ValueError` for an unknown id.
    `closed_reply(record)` returns the answer for a book whose text stays closed (store-bought,
    another kind than EPUB or PDF, or no file on this Mac), else None. `open(record)` returns the
    book's file as an `EpubBook` or `PdfBook`, downloaded from iCloud first when online only.
    `chapter_titles(record)` maps the chapter numbers of a readable EPUB on disk to their titles.
    `online_only(record)` tells whether iCloud keeps the file online only. `line(record)` returns
    the book as a search line. Every database and book file opens once
    `readable` returns None for its path, the read rules every file tool follows; any other
    answer raises `ValueError` with its reason. `quartz` reads PDFs.
    """

    def __init__(
        self,
        library: BooksLibrary,
        notes: BookNotes,
        file: BookFile,
        quartz: Any,
        readable: Callable[[str], Awaitable[str | None]],
    ):
        self._library = library
        self._notes = notes
        self._file = file
        self._quartz = quartz
        self._readable = readable

    async def allow(self, path: Callable[[], Path]):
        """Raises `ValueError` with the read rules' reason when the path `path()` is closed."""
        reason = await self._readable(str(await asyncio.to_thread(path)))
        if reason is not None:
            raise ValueError(reason)

    async def record(self, asset_id: str) -> BookRecord:
        """Returns the book `asset_id`, raising `ValueError` for an unknown id."""
        await self.allow(self._library.database)
        record = await asyncio.to_thread(self._library.book, asset_id)
        if record is None:
            raise ValueError(UNKNOWN.format(asset_id=asset_id))
        return record

    async def closed_reply(self, record: BookRecord) -> str | None:
        """Returns the answer for a book whose text stays closed, its highlights read, else None."""
        if record.store_bought:
            await self.allow(self._notes.database)
        return await asyncio.to_thread(self.closed, record)

    def closed(self, record: BookRecord) -> str | None:
        """Returns the answer for a book whose text stays closed, else None."""
        if record.store_bought:
            return self._fairplay(record)
        if record.kind not in ("epub", "pdf"):
            return f"«{record.title}» is an {record.kind}; its text is outside my reach."
        if not record.path or not Path(record.path).exists():
            return f"«{record.title}» has no file on this Mac."
        return None

    async def open(self, record: BookRecord) -> EpubBook | PdfBook:
        """Returns the book's file opened, downloaded from iCloud first when online only."""
        path = Path(record.path)
        await self.allow(lambda: path)
        await self._file.local(path, record.title)
        if record.kind == "pdf":
            return await asyncio.to_thread(PdfBook, path, self._quartz)
        book = await asyncio.to_thread(EpubBook, path)
        if book.store_bought():
            await self.allow(self._notes.database)
            raise ValueError(await asyncio.to_thread(self._fairplay, record))
        return book

    async def chapter_titles(self, record: BookRecord) -> dict[int | None, str]:
        """Returns the chapter titles of a readable EPUB on disk, else an empty map."""
        if record.kind != "epub" or record.store_bought:
            return {}
        if await asyncio.to_thread(self.closed, record):
            return {}
        path = Path(record.path)
        if await self._readable(record.path) is not None:
            return {}
        if await asyncio.to_thread(self._file.online_only, path):
            return {}
        book = await asyncio.to_thread(EpubBook, path)
        return dict(book.contents())

    def online_only(self, record: BookRecord) -> bool:
        """Returns whether iCloud keeps the book's file online only."""
        return self._file.online_only(Path(record.path))

    def line(self, record: BookRecord) -> str:
        """Returns one book as a search line, its file checked on disk."""
        read = "finished" if record.finished else f"{round(record.progress * 100)}% read"
        if record.store_bought:
            access = "store-bought, text closed"
        elif record.kind not in ("epub", "pdf"):
            access = record.kind
        elif not record.path or not Path(record.path).exists():
            access = "no file on this Mac"
        elif self._file.online_only(Path(record.path)):
            access = "in iCloud, downloads on read"
        else:
            access = "readable"
        shelves = ", ".join(record.collections) or "no collection"
        return (
            f"{record.asset_id} | {record.title} — {record.author} | {record.kind} | {read} | "
            f"{shelves} | {access}"
        )

    def _fairplay(self, record: BookRecord) -> str:
        """Returns the answer for a store-bought book: metadata, progress and highlights."""
        count = self._notes.count(record.asset_id)
        return CLOSED.format(title=record.title, line=self.line(record), count=count)
