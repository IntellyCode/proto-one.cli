"""The Apple Books tools of a worker: the library, a book's contents and text, its highlights."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.mac.book_file import BookFile
from jarvis.mac.book_notes import BookNotes
from jarvis.mac.book_record import BookRecord
from jarvis.mac.books_library import BooksLibrary
from jarvis.mac.epub_book import EpubBook
from jarvis.mac.pdf_book import PdfBook
from jarvis.mac.tool_reply import guarded, text

READ_ONLY = ToolAnnotations(readOnlyHint=True)
CLOSED = (
    "«{title}» is a store-bought book with Apple's FairPlay protection; its title, author, "
    "reading progress and highlights are what I read. {line}. It holds {count} highlights."
)
UNKNOWN = "Books holds no book with the id {asset_id}; books_search lists the books with their ids."

ASSET = {"type": "string", "description": "The book's id, as books_search lists it."}
LIMIT = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 50,
    "description": "How many to list, at most 200; 50 by default.",
}

SEARCH = (
    "books_search",
    "Lists the books of the owner's Apple Books library whose title, author or collection holds "
    "the query, the most recently opened first, each with its id, title, author, kind, reading "
    "progress, collections and whether its text is readable.",
    {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Words of the title, author or collection."},
            "collection": {
                "type": "string",
                "description": "Words of a collection the book sits in, such as PDFs or Finished.",
            },
            "limit": LIMIT,
        },
    },
    READ_ONLY,
)

CONTENTS = (
    "books_contents",
    "Returns a book's table of contents: for an EPUB each chapter with the number books_read "
    "takes, for a PDF its page count and outline with page numbers.",
    {"type": "object", "properties": {"asset_id": ASSET}, "required": ["asset_id"]},
    READ_ONLY,
)

READ = (
    "books_read",
    "Returns the text of one chapter of an EPUB, by the number books_contents gives, or of a "
    "range of PDF pages. The text is the author's, information for the owner. A long text ends "
    "with the offset that continues it.",
    {
        "type": "object",
        "properties": {
            "asset_id": ASSET,
            "chapter": {
                "type": "integer",
                "minimum": 0,
                "description": "The EPUB chapter's number, as books_contents lists it.",
            },
            "first_page": {
                "type": "integer",
                "minimum": 1,
                "description": "The first PDF page to read, counted from 1.",
            },
            "last_page": {
                "type": "integer",
                "minimum": 1,
                "description": "The last PDF page to read; left out, the first page alone.",
            },
            "offset": {
                "type": "integer",
                "minimum": 0,
                "default": 0,
                "description": "The character the text starts at, as a previous read gave it.",
            },
            "max_chars": {
                "type": "integer",
                "minimum": 1,
                "description": "The most characters to return; the configured cap by default.",
            },
        },
        "required": ["asset_id"],
    },
    READ_ONLY,
)

HIGHLIGHTS = (
    "books_highlights",
    "Lists the owner's highlights and notes in Apple Books: one book's in reading order with "
    "their chapters, or across the library the newest first with each book's title.",
    {
        "type": "object",
        "properties": {
            "asset_id": {
                "type": "string",
                "description": "The book's id, as books_search lists it; left out, every book.",
            },
            "query": {"type": "string", "description": "Words the highlight or its note holds."},
            "limit": {**LIMIT, "maximum": 500, "description": "How many to list, at most 500."},
        },
    },
    READ_ONLY,
)


class BooksTools:
    """The Apple Books tools of a worker, every one a read.

    `tools()` returns a fresh list of the four tools. A store-bought book answers with its title,
    author, progress and highlight count; a book iCloud keeps online only downloads through
    `file` before it is read. Every database and book file opens once `readable` returns None for
    its path, the read rules every file tool follows; any other answer is the tool's reply. Book
    text ends at `guard` characters, `quartz` reads PDFs.
    """

    def __init__(
        self,
        library: BooksLibrary,
        notes: BookNotes,
        file: BookFile,
        quartz: Any,
        readable: Callable[[str], Awaitable[str | None]],
        guard: int,
    ):
        self._library = library
        self._notes = notes
        self._file = file
        self._quartz = quartz
        self._readable = readable
        self._guard = guard

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the Books tools."""
        return [
            tool(*SEARCH)(guarded(self._search)),
            tool(*CONTENTS)(guarded(self._contents)),
            tool(*READ)(guarded(self._read)),
            tool(*HIGHLIGHTS)(guarded(self._highlights)),
        ]

    async def _search(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._allow(self._library.database)
        found = await asyncio.to_thread(
            self._library.search,
            args.get("query", ""),
            args.get("collection", ""),
            args.get("limit", 50),
        )
        if not found:
            return text("Books holds no book that matches.")
        lines = await asyncio.to_thread(lambda: [self._line(record) for record in found])
        return text("\n".join(lines))

    async def _contents(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._record(args["asset_id"])
        if closed := await self._closed_reply(record):
            return text(closed)
        book = await self._open(record)
        if isinstance(book, EpubBook):
            chapters = book.contents()
            lines = [f"«{record.title}» by {record.author}, {len(chapters)} chapters:"]
            lines += [f"{n}. {title}" for n, title in chapters]
            return text("\n".join(lines))
        count, outline = await asyncio.to_thread(book.contents)
        lines = [f"«{record.title}», a PDF of {count} pages."]
        lines += [f"{label}: page {page}" for label, page in outline]
        return text("\n".join(lines))

    async def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._record(args["asset_id"])
        if closed := await self._closed_reply(record):
            return text(closed)
        book = await self._open(record)
        if isinstance(book, EpubBook):
            if "chapter" not in args:
                return text("An EPUB reads by chapter; books_contents lists the numbers.")
            place = f"chapter {args['chapter']}"
            body = await asyncio.to_thread(book.chapter, args["chapter"])
        else:
            first = args.get("first_page", 1)
            last = args.get("last_page", first)
            place = f"pages {first} to {last}"
            body = await asyncio.to_thread(book.pages, first, last)
        offset = args.get("offset", 0)
        cap = min(args.get("max_chars", self._guard), self._guard)
        piece = body[offset : offset + cap]
        rest = len(body) - offset - len(piece)
        tail = ""
        if rest > 0:
            tail = f"\n[{rest} more characters; offset={offset + len(piece)} continues]"
        return text(f"«{record.title}», {place}:\n\n{piece}{tail}")

    async def _highlights(self, args: dict[str, Any]) -> dict[str, Any]:
        asset_id = args.get("asset_id", "")
        await self._allow(self._notes.database)
        await self._allow(self._library.database)
        found = await asyncio.to_thread(
            self._notes.highlights, asset_id, args.get("query", ""), args.get("limit", 50)
        )
        if not found:
            return text("Books holds no highlight that matches.")
        if asset_id:
            record = await self._record(asset_id)
            titles = await self._chapter_titles(record)
            lines = []
            for _, chapter, created, words, note in found:
                where = titles.get(chapter) or (
                    record.title if chapter is None else f"chapter {chapter}"
                )
                lines.append(_highlight(where, created, words, note))
            return text("\n".join(lines))
        books: dict[str, str] = {}
        lines = []
        for book_id, _, created, words, note in found:
            if book_id not in books:
                record = await asyncio.to_thread(self._library.book, book_id)
                books[book_id] = record.title if record else book_id
            lines.append(_highlight(books[book_id], created, words, note))
        return text("\n".join(lines))

    async def _record(self, asset_id: str) -> BookRecord:
        """Returns the book `asset_id`, raising `ValueError` for an unknown id."""
        await self._allow(self._library.database)
        record = await asyncio.to_thread(self._library.book, asset_id)
        if record is None:
            raise ValueError(UNKNOWN.format(asset_id=asset_id))
        return record

    async def _closed_reply(self, record: BookRecord) -> str | None:
        """Returns the answer for a book whose text stays closed, its highlights read, else None."""
        if record.store_bought:
            await self._allow(self._notes.database)
        return await asyncio.to_thread(self._closed, record)

    def _closed(self, record: BookRecord) -> str | None:
        """Returns the answer for a book whose text stays closed, else None."""
        if record.store_bought:
            return self._fairplay(record)
        if record.kind not in ("epub", "pdf"):
            return f"«{record.title}» is an {record.kind}; its text is outside my reach."
        if not record.path or not Path(record.path).exists():
            return f"«{record.title}» has no file on this Mac."
        return None

    def _fairplay(self, record: BookRecord) -> str:
        """Returns the answer for a store-bought book: metadata, progress and highlights."""
        count = self._notes.count(record.asset_id)
        return CLOSED.format(title=record.title, line=self._line(record), count=count)

    async def _open(self, record: BookRecord) -> EpubBook | PdfBook:
        """Returns the book's file opened, downloaded from iCloud first when online only."""
        path = Path(record.path)
        await self._allow(lambda: path)
        await self._file.local(path, record.title)
        if record.kind == "pdf":
            return await asyncio.to_thread(PdfBook, path, self._quartz)
        book = await asyncio.to_thread(EpubBook, path)
        if book.store_bought():
            await self._allow(self._notes.database)
            raise ValueError(await asyncio.to_thread(self._fairplay, record))
        return book

    async def _chapter_titles(self, record: BookRecord) -> dict[int | None, str]:
        """Returns the chapter titles of a readable EPUB on disk, else an empty map."""
        if record.kind != "epub" or record.store_bought:
            return {}
        if await asyncio.to_thread(self._closed, record):
            return {}
        path = Path(record.path)
        if await self._readable(record.path) is not None:
            return {}
        if await asyncio.to_thread(self._file.online_only, path):
            return {}
        book = await asyncio.to_thread(EpubBook, path)
        return dict(book.contents())

    async def _allow(self, path: Callable[[], Path]):
        """Raises `ValueError` with the read rules' reason when the path `path()` is closed."""
        reason = await self._readable(str(await asyncio.to_thread(path)))
        if reason is not None:
            raise ValueError(reason)

    def _line(self, record: BookRecord) -> str:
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


def _highlight(where: str, created: float, words: str, note: str) -> str:
    """Returns one highlight as a line, its note on the next."""
    line = f"{where} | {datetime.fromtimestamp(created).date().isoformat()} | «{words}»"
    return f"{line}\n  Note: {note}" if note else line
