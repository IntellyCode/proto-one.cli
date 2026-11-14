import asyncio
import json
import os
import time
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePosixPath

from loguru import logger

from jarvis.contracts import FileEntry
from jarvis.memory.kv_store import KvStore
from jarvis.places.file_search import FileSearch

KEY = "heartbeat.wikis"
REFRESH_S = 86_400.0
CHECK_S = 3_600.0
LAYOUT = ("concepts", "sources")
PLACE_LINE = "a wiki of concept and source pages"


class WikiList:
    """The wiki folders under the root, found through Spotlight and kept in the kv store.

    A wiki is a folder whose `wiki` subfolder holds `concepts` or `sources`; a wiki inside another
    wiki belongs to the outer one. `current()` returns the wiki folders relative to the root in
    POSIX form, sorted. `find()` asks `FileSearch.folders_named` for the `concepts` and `sources`
    folders and returns the wiki folders above them. `run()` loads the stored list, then every
    `CHECK_S` seconds searches again on a worker thread once the stored list is older than
    `REFRESH_S`, stores the list with its time under `KEY`, logs how many wikis it found and
    remembers each new wiki as a place through `remember`.
    """

    def __init__(
        self,
        root: Path,
        search: FileSearch,
        kv: KvStore,
        remember: Callable[[str, str], Awaitable[str]],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._root = root
        self._search = search
        self._kv = kv
        self._remember = remember
        self._clock = clock
        self._sleep = sleep
        self._stored = False
        self._ts = 0.0
        self._wikis: list[str] = []

    def current(self) -> list[str]:
        """Returns the wiki folders relative to the root in POSIX form, sorted."""
        return list(self._wikis)

    async def find(self) -> list[str]:
        """Returns the wiki folders above the `concepts` and `sources` folders.

        `FileSearch.folders_named` finds the marker folders under the root.
        """
        found = await self._search.folders_named(list(LAYOUT))
        return await asyncio.to_thread(self._wikis_of, found.entries)

    def _wikis_of(self, entries: list[FileEntry]) -> list[str]:
        real_root = os.path.realpath(self._root)
        found: list[str] = []
        for entry in entries:
            marker = Path(entry.path)
            if marker.parent.name != "wiki":
                continue
            relative = os.path.relpath(os.path.realpath(marker.parent.parent), real_root)
            wiki = "" if relative == "." else PurePosixPath(relative).as_posix()
            if wiki not in found:
                found.append(wiki)
        return sorted(
            wiki
            for wiki in found
            if not any(
                outer != wiki and (outer == "" or wiki.startswith(outer + "/"))
                for outer in found
            )
        )

    async def refresh_if_due(self) -> None:
        """Searches for the wikis when the stored list is due and remembers each new one."""
        if not self._stored:
            stored = await self._kv.get(KEY)
            if stored is not None:
                state = json.loads(stored)
                self._wikis = list(state["wikis"])
                self._ts = float(state["ts"])
                self._stored = True
        if self._stored and self._clock() - self._ts < REFRESH_S:
            return
        previous = self._wikis
        wikis = await self.find()
        self._wikis = wikis
        self._ts = self._clock()
        self._stored = True
        await self._kv.set(KEY, json.dumps({"ts": self._ts, "wikis": wikis}))
        logger.info("Wikis under {}: {}", self._root, len(wikis))
        for wiki in wikis:
            if wiki in previous:
                continue
            path = str(self._root / wiki)
            line = await self._remember(path, PLACE_LINE)
            if line != f"Remembered {path}.":
                logger.info("{}", line)

    async def run(self) -> None:
        """Refreshes the wiki list when it is due, every `CHECK_S` seconds until cancelled.

        A refresh that fails is logged, and the next check tries again.
        """
        while True:
            try:
                await self.refresh_if_due()
            except Exception:
                logger.exception("Wiki refresh under {} failed", self._root)
            await self._sleep(CHECK_S)
