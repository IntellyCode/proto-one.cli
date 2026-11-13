import random
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.heartbeat.wiki_picker import WikiPicker
from jarvis.intentions.intention_store import IntentionStore

if TYPE_CHECKING:
    from jarvis.heartbeat.document_picker import DocumentPicker


class Curiosity:
    """Chooses what the heartbeat reads in one tick.

    `next_reads(count)` returns up to `count` distinct pages relative to the root, and none
    while `paused()` holds. While an open curiosity intention stands, the newest one's subject
    directs each read through the document picker; a read it leaves without a document falls
    back to the undirected order. Undirected, a seeded draw below `share` offers the read to
    the document picker first and the wiki picker second, and a draw at or above it the other
    way round. `remember(page)` stores the digest of a page the wiki picker chose.
    """

    def __init__(
        self,
        wikis: WikiPicker,
        documents: "DocumentPicker",
        intentions: IntentionStore,
        paused: Callable[[], bool],
        share: float,
        seed: int,
    ) -> None:
        self._wikis = wikis
        self._documents = documents
        self._intentions = intentions
        self._paused = paused
        self._share = share
        self._random = random.Random(seed)
        self._from_wiki: set[Path] = set()

    async def next_reads(self, count: int) -> list[Path]:
        """Returns up to `count` distinct pages relative to the root.

        Args:
            count: How many reads the tick runs at once.

        Returns:
            The pages in the order they were chosen, empty while reading is paused.
        """
        if self._paused():
            logger.debug("Heartbeat held: reading paused")
            return []
        open_subjects = await self._intentions.curiosity()
        subject = open_subjects[0].text if open_subjects else None
        reads: list[Path] = []
        taken: set[str] = set()
        for _ in range(count):
            page = await self._pick(subject, taken)
            if page is None:
                break
            taken.add(page.as_posix())
            reads.append(page)
        return reads

    async def remember(self, page: Path) -> None:
        """Stores the digest of a page the wiki picker chose."""
        if page in self._from_wiki:
            self._from_wiki.discard(page)
            await self._wikis.remember(page)

    async def _pick(self, subject: str | None, taken: set[str]) -> Path | None:
        if subject is not None:
            page = await self._documents.next_document(subject, taken)
            if page is not None:
                logger.info("Heartbeat reads {} (directed by {})", page, subject)
                return page
        page = await self._undirected(taken)
        if page is not None:
            logger.info("Heartbeat reads {}", page)
        return page

    async def _undirected(self, taken: set[str]) -> Path | None:
        if self._random.random() < self._share:
            page = await self._documents.next_document(None, taken)
            return page if page is not None else await self._wiki(taken)
        page = await self._wiki(taken)
        return page if page is not None else await self._documents.next_document(None, taken)

    async def _wiki(self, taken: set[str]) -> Path | None:
        page = await self._wikis.next_page(frozenset(taken))
        if page is not None:
            self._from_wiki.add(page)
        return page
