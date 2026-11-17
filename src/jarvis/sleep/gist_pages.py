import asyncio

from loguru import logger

from jarvis.contracts import WikiPage
from jarvis.mac.book_chapters import PREFIX, BookChapters
from jarvis.wiki import WikiReader


class GistPages:
    """Reads the pages that gists remember.

    Wiki pages read through `WikiReader`; the book chapters with ids `book:<asset id>#<chapter>`
    read through `BookChapters`.

    `page(path)` returns the page, or None when it is gone from the folder or the library, when
    the path is a chapter and `books` is None, or when the book is still downloading.
    `digest(path, known)` returns the page's digest; a chapter whose library is unavailable
    (`books` None, Books busy, or a download pending) answers `known`.
    """

    def __init__(self, reader: WikiReader, books: BookChapters | None):
        self._reader = reader
        self._books = books

    async def page(self, path: str) -> WikiPage | None:
        """Returns the page at `path`, or None."""
        try:
            if path.startswith(PREFIX):
                return None if self._books is None else await self._books.page(path)
            return await asyncio.to_thread(self._reader.read, path)
        except (FileNotFoundError, ValueError, TimeoutError):
            logger.info("Gist page {} is out of reach", path)
            return None

    async def digest(self, path: str, known: str) -> str | None:
        """Returns the digest of the page at `path`, `known` while a chapter's library is shut."""
        if not path.startswith(PREFIX):
            try:
                return await asyncio.to_thread(self._reader.digest, path)
            except (FileNotFoundError, ValueError):
                return None
        if self._books is None:
            return known
        try:
            page = await self._books.page(path)
        except (RuntimeError, TimeoutError):
            return known
        except (FileNotFoundError, ValueError):
            return None
        return page.sha256
