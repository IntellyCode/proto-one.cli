import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePosixPath

from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.wiki import WikiReader

DIGEST_KEY = "heartbeat.page_sha256:"
GIST_PAGES = ("*/wiki/concepts/*.md", "*/wiki/sources/*.md")


class WikiPicker:
    """Chooses the wiki page of the next heartbeat tick.

    Candidates are the concept and source pages `WikiReader` lists (those matching `GIST_PAGES`),
    as paths relative to the wiki root, last read
    more than `reread_after_h` hours ago, in three groups: never-read pages in path order; pages
    whose SHA-256 differs from the digest `remember()` stored after their last completed tick,
    least recently read first; and pages whose gist review is due, earliest due first. Pages in
    `exclude` are passed over. A seeded draw below `interest_share` first offers the candidates
    to `interest_page`; its page is the pick, and when it returns None the first candidate is.
    """

    def __init__(
        self,
        reader: WikiReader,
        log: HeartbeatLog,
        kv: KvStore,
        memories: MemoryRepository,
        reread_after_h: int,
        interest_page: Callable[[list[str]], Awaitable[str | None]],
        interest_share: float,
        seed: int,
    ) -> None:
        self._reader = reader
        self._log = log
        self._kv = kv
        self._memories = memories
        self._reread_after_s = reread_after_h * 3600.0
        self._interest_page = interest_page
        self._interest_share = interest_share
        self._random = random.Random(seed)
        self._digests: dict[Path, str] = {}

    async def next_page(self, exclude: frozenset[str] = frozenset()) -> Path | None:
        """Returns the next page to read, relative to the wiki root.

        Args:
            exclude: Pages to pass over, by their path relative to the wiki root.

        Returns:
            The page, or None when no page is unread, changed or due for review.
        """
        now = time.time()
        pages = [
            page
            for page in await asyncio.to_thread(self._reader.pages)
            if any(PurePosixPath(page).match(pattern) for pattern in GIST_PAGES)
        ]
        reads = {page: await self._log.last_read(page) for page in pages}
        eligible = [page for page in pages if (reads[page] or 0.0) <= now - self._reread_after_s]
        unread = [page for page in eligible if reads[page] is None]
        read = sorted((page for page in eligible if reads[page] is not None), key=reads.get)
        digests = {page: await asyncio.to_thread(self._reader.digest, page) for page in read}
        changed = [
            page for page in read if digests[page] != await self._kv.get(DIGEST_KEY + page)
        ]
        due = [
            gist.attrs["page"]
            for gist in await self._memories.gists_due(now)
            if gist.attrs["page"] in digests and gist.attrs["page"] not in changed
        ]
        candidates = [
            page for page in dict.fromkeys([*unread, *changed, *due]) if page not in exclude
        ]
        if not candidates:
            return None
        pick = None
        if self._random.random() < self._interest_share:
            pick = await self._interest_page(candidates)
        pick = pick or candidates[0]
        digest = digests.get(pick) or await asyncio.to_thread(self._reader.digest, pick)
        self._digests[Path(pick)] = digest
        return Path(pick)

    async def remember(self, page: Path) -> None:
        """Stores the digest `page` had when `next_page()` returned it."""
        await self._kv.set(DIGEST_KEY + page.as_posix(), self._digests.pop(page))
