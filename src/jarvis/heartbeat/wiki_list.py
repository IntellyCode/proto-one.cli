import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.heartbeat.folder_walk import FolderWalk
from jarvis.memory.kv_store import KvStore

KEY = "heartbeat.wikis"
REFRESH_S = 86_400.0
CHECK_S = 3_600.0
LAYOUT = ("concepts", "sources")
PLACE_LINE = "a wiki of concept and source pages"


class WikiList:
    """The wiki folders under the root, found by a bounded walk and kept in the kv store.

    A wiki is a folder whose `wiki` subfolder holds `concepts` or `sources`, at any depth the walk
    reaches; a wiki inside another wiki belongs to the outer one. `current()` returns the wiki
    folders relative to the root in POSIX form, sorted. `find()` walks the root and returns that
    list. `run()` loads the stored list, then every `CHECK_S` seconds walks the root again on a
    worker thread once the stored list is older than `REFRESH_S`, stores the list with its time
    under `KEY`, logs how many wikis it found and remembers each new wiki as a place through
    `remember`.
    """

    def __init__(
        self,
        root: Path,
        walk: FolderWalk,
        kv: KvStore,
        remember: Callable[[str, str], Awaitable[str]],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._root = root
        self._walk = walk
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

    def find(self) -> list[str]:
        """Walks the root and returns the wiki folders relative to it in POSIX form, sorted."""
        found = [
            relative
            for relative, dirs, _ in self._walk.folders(self._root)
            if "wiki" in dirs
            and any((self._root / relative / "wiki" / name).is_dir() for name in LAYOUT)
        ]
        return sorted(
            wiki
            for wiki in found
            if not any(
                outer != wiki and (outer == "" or wiki.startswith(outer + "/"))
                for outer in found
            )
        )

    async def refresh_if_due(self) -> None:
        """Walks for the wikis when the stored list is due and remembers each new one."""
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
        wikis = await asyncio.to_thread(self.find)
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
