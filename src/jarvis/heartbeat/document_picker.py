import asyncio
import os
import time
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from loguru import logger

from jarvis.heartbeat.folder_walk import FolderWalk
from jarvis.memory.embedder import Embedder
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.turn_log import TurnLog

DOCUMENT_SUFFIXES = (".md", ".txt", ".rst", ".tex", ".pdf")
DOCUMENT_GUARD = 10_000_000
REFRESH_S = 3_600.0
POOL = 300
TALK_TURNS = 20


class DocumentPicker:
    """Chooses a document under the root for the heartbeat to read.

    A `FolderWalk` of a start folder lists every file whose name ends in a suffix of
    `DOCUMENT_SUFFIXES` or starts with `README`, as its path relative to the root with its
    modification time; each listing refreshes after `REFRESH_S` seconds, on a worker thread. A
    candidate is a file read never or before its last change and outside `exclude`.

    Every listing leaves out the folders `leave_out` names and every hidden folder directly
    inside the root, each by its real path with everything inside it, every file a pattern of
    `deny` matches by its path or its real path, and every text document above `DOCUMENT_GUARD`
    bytes.

    Undirected, the candidates are the root's files changed within `days` days outside every wiki;
    the newest `POOL` rank by the cosine of their path with the text of the owner's last
    `TALK_TURNS` turns, plus their freshness, one minus their age over `days` days. A subject that
    is the absolute path of a folder inside the root directs the pick to that folder's files, wiki
    pages included, newest first. Any other subject is a topic: the newest `POOL` candidates of the
    whole root, wiki pages included, rank by the cosine of their path with the topic.
    """

    def __init__(
        self,
        root: Path,
        wikis: Callable[[], list[str]],
        walk: FolderWalk,
        log: HeartbeatLog,
        turns: TurnLog,
        embedder: Embedder,
        days: int,
        clock: Callable[[], float] = time.time,
        *,
        leave_out: list[Path],
        deny: list[str],
    ) -> None:
        self._root = root
        self._wikis = wikis
        self._walk = walk
        self._log = log
        self._turns = turns
        self._embedder = embedder
        self._days = days
        self._clock = clock
        self._leave_out = [os.path.realpath(folder) for folder in leave_out]
        self._deny = [
            str(Path.home()) + p[1:] if p == "~" or p.startswith("~/") else p for p in deny
        ]
        self._cache: dict[str, tuple[float, list[tuple[str, float]]]] = {}

    async def next_document(self, subject: str | None, exclude: set[str]) -> Path | None:
        """Returns the next document to read, relative to the root, or None when none is due."""
        now = self._clock()
        folder = self._subject_folder(subject)
        if folder is not None:
            candidates = await self._candidates(await self._files(folder), exclude)
            pick = candidates[0][0] if candidates else None
        elif subject is None:
            candidates = await self._candidates(
                await self._files(self._root),
                exclude,
                lambda page, mtime: self._recent(page, mtime, now),
            )
            pick = await self._undirected(candidates, now)
        else:
            candidates = await self._candidates(await self._files(self._root), exclude)
            pick = await self._by_topic(candidates, subject)
        logger.debug("Document pick {} ({} candidates, subject {})", pick, len(candidates), subject)
        return None if pick is None else Path(pick)

    async def _files(self, start: Path) -> list[tuple[str, float]]:
        cached = self._cache.get(str(start))
        now = self._clock()
        if cached is None or now - cached[0] > REFRESH_S:
            listed = await asyncio.to_thread(self._list, start)
            self._cache[str(start)] = (now, listed)
            return listed
        return cached[1]

    def _list(self, start: Path) -> list[tuple[str, float]]:
        left = self._left_out()
        listed = []
        for relative, _, files in self._walk.folders(start):
            folder = start / relative
            real_folder = os.path.realpath(folder)
            if any(os.path.commonpath([real_folder, out]) == out for out in left):
                continue
            for name in files:
                if not (name.endswith(DOCUMENT_SUFFIXES) or name.startswith("README")):
                    continue
                full = folder / name
                real = os.path.join(real_folder, name)
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                if not name.endswith(".pdf") and stat.st_size > DOCUMENT_GUARD:
                    continue
                if self._denied(str(full), real):
                    continue
                listed.append(
                    (Path(os.path.relpath(full, self._root)).as_posix(), stat.st_mtime)
                )
        listed.sort(key=lambda item: item[1], reverse=True)
        return listed

    def _left_out(self) -> list[str]:
        left = list(self._leave_out)
        try:
            with os.scandir(self._root) as scanned:
                for entry in scanned:
                    if entry.name.startswith(".") and entry.is_dir():
                        left.append(os.path.realpath(entry.path))
        except OSError:
            return self._leave_out
        return left

    def _denied(self, full: str, real: str) -> bool:
        return any(
            PurePosixPath(spelling).full_match(pattern)
            for spelling in (full, real)
            for pattern in self._deny
        )

    async def _candidates(
        self,
        listed: list[tuple[str, float]],
        exclude: set[str],
        keep: Callable[[str, float], bool] | None = None,
    ) -> list[tuple[str, float]]:
        candidates = []
        for page, mtime in listed:
            if len(candidates) >= POOL:
                break
            if page in exclude or (keep is not None and not keep(page, mtime)):
                continue
            if not await self._unread(page, mtime):
                continue
            candidates.append((page, mtime))
        return candidates

    async def _unread(self, page: str, mtime: float) -> bool:
        last = await self._log.last_read(page)
        return last is None or last < mtime

    def _subject_folder(self, subject: str | None) -> Path | None:
        if subject is None:
            return None
        folder = Path(subject)
        if (
            folder.is_absolute()
            and folder.is_dir()
            and folder.resolve().is_relative_to(self._root.resolve())
        ):
            return folder
        return None

    def _recent(self, page: str, mtime: float, now: float) -> bool:
        return now - mtime <= self._days * 86_400.0 and not self._in_wiki(page)

    def _in_wiki(self, page: str) -> bool:
        return any(wiki == "" or page.startswith(wiki + "/") for wiki in self._wikis())

    async def _undirected(self, candidates: list[tuple[str, float]], now: float) -> str | None:
        if not candidates:
            return None
        talk = " ".join(
            turn.text for turn in await self._turns.recent(TALK_TURNS) if turn.speaker == "user"
        )
        if not talk:
            return candidates[0][0]
        vectors = await self._embedder.documents([page for page, _ in candidates])
        talk_vector = await self._embedder.query(talk)
        scored = [
            (page, float(vector @ talk_vector) + _freshness(mtime, now, self._days))
            for (page, mtime), vector in zip(candidates, vectors, strict=True)
        ]
        return max(scored, key=lambda item: item[1])[0]

    async def _by_topic(self, candidates: list[tuple[str, float]], subject: str) -> str | None:
        if not candidates:
            return None
        vectors = await self._embedder.documents([page for page, _ in candidates])
        subject_vector = await self._embedder.query(subject)
        scored = [
            (page, float(vector @ subject_vector))
            for (page, _), vector in zip(candidates, vectors, strict=True)
        ]
        return max(scored, key=lambda item: item[1])[0]


def _freshness(mtime: float, now: float, days: int) -> float:
    return 1.0 - (now - mtime) / (days * 86_400.0)
