"""The Apple Books tools: the library, a book's contents and text, its highlights."""

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Any

from jarvis.mac.books.book_access import BookAccess
from jarvis.mac.books.book_file import BookFile
from jarvis.mac.books.book_notes import BookNotes
from jarvis.mac.books.books_args import Book, Highlights, Read, Search
from jarvis.mac.books.books_library import BooksLibrary
from jarvis.mac.books.epub_book import EpubBook
from jarvis.mac.long_text import page
from jarvis.tools import Act, Tool

GUARD = 40000
"""The most characters of book text one reply returns."""
MORE = "\n[{rest} more characters; offset={end} continues]"


class BooksTools:
    """The Apple Books tools, every one a read.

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
        readable: Callable[[str], str | None],
        guard: int = GUARD,
    ):
        self._library = library
        self._notes = notes
        self._access = BookAccess(library, notes, file, quartz, readable)
        self._guard = guard

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the Books tools."""
        return [
            Tool(
                "books_search",
                "Lists the books of the owner's Apple Books library whose title, author or "
                "collection "
                "holds the query.\n"
                "\n"
                "- The most recently opened come first.\n"
                "- Each line holds the book's id, title, author, kind, reading progress, "
                "collections and "
                "whether its text is readable.",
                Search,
                Act.LOOK,
                self._search,
                agents=True,
                reads=True,
            ),
            Tool(
                "books_contents",
                "Returns a book's table of contents.\n"
                "\n"
                "- An EPUB lists each chapter with the number `books_read` takes.\n"
                "- A PDF lists its page count and its outline with page numbers.",
                Book,
                Act.LOOK,
                self._contents,
                agents=True,
                reads=True,
            ),
            Tool(
                "books_read",
                "Returns the text of one EPUB chapter or of a range of PDF pages.\n"
                "\n"
                "- An EPUB chapter is picked by the number `books_contents` gives.\n"
                "- The text is the author's: information for the owner.\n"
                "- A long text ends with the offset that continues it.",
                Read,
                Act.LOOK,
                self._read,
                agents=True,
                reads=True,
            ),
            Tool(
                "books_highlights",
                "Lists the owner's highlights and notes in Apple Books.\n"
                "\n"
                "- One book's highlights come in reading order with their chapters.\n"
                "- Across the library they come newest first with each book's title.",
                Highlights,
                Act.LOOK,
                self._highlights,
                agents=True,
                reads=True,
            ),
        ]

    async def _search(self, args: Search) -> str:
        await self._access.allow(self._library.database)
        found = await asyncio.to_thread(
            self._library.search, args.query, args.collection, args.limit
        )
        if not found:
            return "Books holds no book that matches."
        lines = await asyncio.to_thread(lambda: [self._access.line(record) for record in found])
        return "\n".join(lines)

    async def _contents(self, args: Book) -> str:
        record = await self._access.record(args.asset_id)
        if closed := await self._access.closed_reply(record):
            return closed
        book = await self._access.open(record)
        if isinstance(book, EpubBook):
            chapters = book.contents()
            lines = [f"«{record.title}» by {record.author}, {len(chapters)} chapters:"]
            lines += [f"{n}. {title}" for n, title in chapters]
            return "\n".join(lines)
        count, outline = await asyncio.to_thread(book.contents)
        lines = [f"«{record.title}», a PDF of {count} pages."]
        lines += [f"{label}: page {page}" for label, page in outline]
        return "\n".join(lines)

    async def _read(self, args: Read) -> str:
        record = await self._access.record(args.asset_id)
        if closed := await self._access.closed_reply(record):
            return closed
        book = await self._access.open(record)
        if isinstance(book, EpubBook):
            if args.chapter is None:
                return "An EPUB reads by chapter; books_contents lists the numbers."
            place = f"chapter {args.chapter}"
            body = await asyncio.to_thread(book.chapter, args.chapter)
        else:
            first = args.first_page
            last = first if args.last_page is None else args.last_page
            place = f"pages {first} to {last}"
            body = await asyncio.to_thread(book.pages, first, last)
        cap = self._guard if args.max_chars is None else min(args.max_chars, self._guard)
        return f"«{record.title}», {place}:\n\n{page(body, args.offset, cap, MORE)}"

    async def _highlights(self, args: Highlights) -> str:
        await self._access.allow(self._notes.database)
        await self._access.allow(self._library.database)
        found = await asyncio.to_thread(
            self._notes.highlights, args.asset_id, args.query, args.limit
        )
        if not found:
            return "Books holds no highlight that matches."
        if args.asset_id:
            record = await self._access.record(args.asset_id)
            titles = await self._access.chapter_titles(record)
            lines = []
            for _, chapter, created, words, note in found:
                where = titles.get(chapter) or (
                    record.title if chapter is None else f"chapter {chapter}"
                )
                lines.append(_highlight(where, created, words, note))
            return "\n".join(lines)
        books: dict[str, str] = {}
        lines = []
        for book_id, _, created, words, note in found:
            if book_id not in books:
                record = await asyncio.to_thread(self._library.book, book_id)
                books[book_id] = record.title if record else book_id
            lines.append(_highlight(books[book_id], created, words, note))
        return "\n".join(lines)


def _highlight(where: str, created: float, words: str, note: str) -> str:
    """Returns one highlight as a line, its note on the next."""
    line = f"{where} | {datetime.fromtimestamp(created).date().isoformat()} | «{words}»"
    return f"{line}\n  Note: {note}" if note else line
