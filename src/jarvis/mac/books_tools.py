"""The Apple Books tools of a worker: the library, a book's contents and text, its highlights."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.book_access import BookAccess
from jarvis.mac.book_file import BookFile
from jarvis.mac.book_notes import BookNotes
from jarvis.mac.books_library import BooksLibrary
from jarvis.mac.epub_book import EpubBook
from jarvis.mac.tool_reply import LIMIT, guarded
from jarvis.sdk.tool_reply import READ_ONLY, text

ASSET = {"type": "string", "description": "The book's id, as books_search lists it."}

SEARCH = (
    "books_search",
    "Lists the books of the owner's Apple Books library whose title, author or collection "
    "holds the query.\n"
    "\n"
    "- The most recently opened come first.\n"
    "- Each line holds the book's id, title, author, kind, reading progress, collections and "
    "whether its text is readable.",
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
    "Returns a book's table of contents.\n"
    "\n"
    "- An EPUB lists each chapter with the number `books_read` takes.\n"
    "- A PDF lists its page count and its outline with page numbers.",
    {"type": "object", "properties": {"asset_id": ASSET}, "required": ["asset_id"]},
    READ_ONLY,
)

READ = (
    "books_read",
    "Returns the text of one EPUB chapter or of a range of PDF pages.\n"
    "\n"
    "- An EPUB chapter is picked by the number `books_contents` gives.\n"
    "- The text is the author's: information for the owner.\n"
    "- A long text ends with the offset that continues it.",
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
    "Lists the owner's highlights and notes in Apple Books.\n"
    "\n"
    "- One book's highlights come in reading order with their chapters.\n"
    "- Across the library they come newest first with each book's title.",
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
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = (
        "Apple Books: search the library, read the contents, the text and the highlights "
        "and notes of a book."
    )
    JUDGED: frozenset[str] = frozenset()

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
        self._access = BookAccess(library, notes, file, quartz, readable)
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
        await self._access.allow(self._library.database)
        found = await asyncio.to_thread(
            self._library.search,
            args.get("query", ""),
            args.get("collection", ""),
            args.get("limit", 50),
        )
        if not found:
            return text("Books holds no book that matches.")
        lines = await asyncio.to_thread(lambda: [self._access.line(record) for record in found])
        return text("\n".join(lines))

    async def _contents(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._access.record(args["asset_id"])
        if closed := await self._access.closed_reply(record):
            return text(closed)
        book = await self._access.open(record)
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
        record = await self._access.record(args["asset_id"])
        if closed := await self._access.closed_reply(record):
            return text(closed)
        book = await self._access.open(record)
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
        await self._access.allow(self._notes.database)
        await self._access.allow(self._library.database)
        found = await asyncio.to_thread(
            self._notes.highlights, asset_id, args.get("query", ""), args.get("limit", 50)
        )
        if not found:
            return text("Books holds no highlight that matches.")
        if asset_id:
            record = await self._access.record(asset_id)
            titles = await self._access.chapter_titles(record)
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


def _highlight(where: str, created: float, words: str, note: str) -> str:
    """Returns one highlight as a line, its note on the next."""
    line = f"{where} | {datetime.fromtimestamp(created).date().isoformat()} | «{words}»"
    return f"{line}\n  Note: {note}" if note else line
