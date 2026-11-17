import asyncio
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from jarvis.heartbeat.document_picker import DocumentPicker
from jarvis.heartbeat.steer import Steer
from jarvis.mac.book_chapters import BookChapters
from jarvis.places.file_search import FileSearch
from jarvis.wiki.wiki_reader import WikiReader

AROUND_READS = 3


class SteerPicker:
    """Chooses the page a curiosity steer reads next.

    A folder steer reads its folder first, newest file first, through the document picker.
    Then the searches run in order, the subject of a topic steer first and then the cues of each
    of the newest `AROUND_READS` on-idea reads joined with " OR ", newest read first, each through
    `FileSearch.find`; the pick is the first file of the first search that the document picker
    admits, in the search's order. Past the searches, the first admitted wiki page that an
    on-idea wiki page links to is the pick. With `books`, a topic steer tries the chapter of the
    first book of the owner's Apple Books library whose title, author or collection holds every
    word of its subject, after the searches and before the links.
    """

    def __init__(
        self,
        documents: DocumentPicker,
        search: FileSearch,
        reader: WikiReader,
        wikis: Callable[[], list[str]],
        books: BookChapters | None = None,
    ):
        self._documents = documents
        self._search = search
        self._reader = reader
        self._wikis = wikis
        self._books = books

    async def next_page(self, steer: Steer, exclude: set[str]) -> Path | None:
        """Returns the next page for `steer`, relative to the root, or None when none is found."""
        folder = await self._documents.folder_of(steer.subject)
        if folder is not None:
            page = await self._documents.next_document(folder, exclude)
            if page is not None:
                return page
        known = [read for read in steer.reads if read.on_subject][-AROUND_READS:]
        searches = ([] if folder is not None else [steer.subject]) + [
            " OR ".join(read.cues) for read in reversed(known) if read.cues
        ]
        for search in searches:
            found = await self._search.find(search)
            files = [entry.path for entry in found.entries if entry.kind == "file"]
            admitted = await self._documents.admitted(files, exclude)
            if admitted:
                logger.info(
                    "Steer {} picks {} (search {!r}, {} matches)",
                    steer.intention_id,
                    admitted[0],
                    search,
                    found.total,
                )
                return Path(admitted[0])
        if folder is None and self._books is not None:
            try:
                picks = await self._books.candidates(exclude, 1, steer.subject)
            except (ValueError, RuntimeError, OSError) as error:
                logger.warning("Steer {} finds no book: {}", steer.intention_id, error)
                picks = []
            if picks:
                logger.info("Steer {} picks {} (a book)", steer.intention_id, picks[0].id)
                return Path(picks[0].id)
        links: list[str] = []
        for read in known:
            links += await asyncio.to_thread(self._linked, read.page)
        admitted = await self._documents.admitted(links, exclude)
        if admitted:
            logger.info("Steer {} picks {} (a link of its reads)", steer.intention_id, admitted[0])
            return Path(admitted[0])
        return None

    def _linked(self, page: str) -> list[str]:
        wikis = [wiki for wiki in self._wikis() if wiki == "" or page.startswith(wiki + "/")]
        if not wikis:
            return []
        wiki = max(wikis, key=len)
        try:
            links = self._reader.read(page).links
        except (OSError, ValueError):
            return []
        return [
            f"{wiki}/wiki/{level}/{target}.md" if wiki else f"wiki/{level}/{target}.md"
            for target in links
            for level in ("concepts", "sources")
        ]
