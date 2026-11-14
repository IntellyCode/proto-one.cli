import asyncio
import os
from pathlib import Path, PurePosixPath

from loguru import logger

from jarvis.contracts import FileEntry
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.places.file_search import FileSearch


class DocumentPicker:
    """Proposes a file under the root for a curiosity steer.

    A candidate is a file unread or changed since its last read, outside `exclude`, outside the
    folders `leave_out` names and every hidden folder directly inside the root (each by its real
    path, with everything inside), and outside every pattern of `deny` by its path or its real
    path. `next_document(folder, exclude)` reads the folder's listing through
    `FileSearch.listing`, newest first, and returns its first candidate file;
    `admitted(paths, exclude)` keeps the candidates among any paths, once each, in order.
    """

    def __init__(
        self,
        root: Path,
        search: FileSearch,
        log: HeartbeatLog,
        *,
        leave_out: list[Path],
        deny: list[str],
    ) -> None:
        self._root = root
        self._search = search
        self._log = log
        self._leave_out = [os.path.realpath(folder) for folder in leave_out]
        self._deny = [
            str(Path.home()) + p[1:] if p == "~" or p.startswith("~/") else p for p in deny
        ]

    async def next_document(self, folder: Path, exclude: set[str]) -> Path | None:
        """Returns the first candidate file of `folder`'s listing, relative to the root, or None."""
        found = await self._search.listing(folder)
        pick = await self._first(found.entries, exclude)
        logger.debug("Document pick {} (folder {})", pick, folder)
        return None if pick is None else Path(pick)

    async def _first(self, entries: list[FileEntry], exclude: set[str]) -> str | None:
        """Returns the first admitted file among `entries`."""
        files = [entry.path for entry in entries if entry.kind == "file"]
        admitted = await self.admitted(files, exclude)
        return admitted[0] if admitted else None

    async def admitted(self, paths: list[str], exclude: set[str]) -> list[str]:
        """Returns the candidate files among `paths`, relative to the root, once each, in order.

        A relative path is relative to the root. An absolute path maps from its real path when
        that path lies inside the root's real path, through names below the root that start
        without a dot. A candidate passes the listing's rules, lies outside `exclude`, and is
        unread or changed since its last read.
        """
        found = await asyncio.to_thread(self._admissible, paths, exclude)
        return [page for page, _ in await self._unread_of(found)]

    def _admissible(self, paths: list[str], exclude: set[str]) -> list[tuple[str, float]]:
        left = self._left_out()
        real_root = os.path.realpath(self._root)
        found: list[tuple[str, float]] = []
        taken: set[str] = set()
        for path in paths:
            if Path(path).is_absolute():
                real = os.path.realpath(path)
                if os.path.commonpath([real, real_root]) != real_root:
                    continue
                relative = PurePosixPath(os.path.relpath(real, real_root)).as_posix()
                full = str(self._root / relative)
            else:
                relative = Path(path).as_posix()
                full = str(self._root / path)
                real = os.path.realpath(full)
                if os.path.commonpath([real, real_root]) != real_root:
                    continue
            if any(part.startswith(".") for part in PurePosixPath(relative).parts):
                continue
            if relative in taken or relative in exclude:
                continue
            mtime = self._mtime(full, real, left)
            if mtime is None:
                continue
            taken.add(relative)
            found.append((relative, mtime))
        return found

    def _mtime(self, full: str, real: str, left: list[str]) -> float | None:
        if any(os.path.commonpath([os.path.dirname(real), out]) == out for out in left):
            return None
        try:
            stat = os.stat(full)
        except OSError:
            return None
        if self._denied(full, real):
            return None
        return stat.st_mtime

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

    async def _unread_of(self, found: list[tuple[str, float]]) -> list[tuple[str, float]]:
        reads = await self._log.last_reads([page for page, _ in found])
        return [
            (page, mtime)
            for page, mtime in found
            if (last := reads.get(page)) is None or last < mtime
        ]

    async def folder_of(self, subject: str) -> Path | None:
        """Returns the folder `subject` names, or None.

        `subject` names a folder when it is the absolute path of a folder inside the root.
        """
        return await asyncio.to_thread(self._folder_named, subject)

    def _folder_named(self, subject: str) -> Path | None:
        folder = Path(subject)
        if (
            folder.is_absolute()
            and folder.is_dir()
            and folder.resolve().is_relative_to(self._root.resolve())
        ):
            return folder
        return None
