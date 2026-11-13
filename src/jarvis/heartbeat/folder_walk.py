import os
from collections import deque
from collections.abc import Iterator
from pathlib import Path

from loguru import logger

SKIPPED = frozenset({
    "Library", "Applications", "System", "Volumes", "node_modules", "__pycache__",
    "site-packages", "venv", "Pictures", "Music", "Movies",
})
WALK_GUARD = 50_000


class FolderWalk:
    """A bounded walk of the folders under a start folder.

    `folders(start)` yields, breadth first, for every folder at most `depth` levels below `start`
    (the start is level 0): its path relative to `start` in POSIX form ("" for the start), the
    names of its subfolders and the names of its files, each list sorted. Names that start with
    "." and the names in `SKIPPED` stay out, folders and files alike. A symlinked folder is
    followed once per real path. A folder that fails to list is passed over. The walk ends after
    `guard` folders and logs that it reached the guard.
    """

    def __init__(self, depth: int, guard: int = WALK_GUARD):
        self._depth = depth
        self._guard = guard

    def folders(self, start: Path) -> Iterator[tuple[str, list[str], list[str]]]:
        """Yields the folders under `start` breadth first, with their subfolder and file names."""
        pending = deque([("", start, 0)])
        seen = {os.path.realpath(start)}
        walked = 0
        while pending:
            relative, path, level = pending.popleft()
            walked += 1
            if walked > self._guard:
                logger.warning(
                    "Folder walk of {} reached its guard of {} folders", start, self._guard
                )
                return
            try:
                with os.scandir(path) as scanned:
                    entries = sorted(scanned, key=lambda entry: entry.name)
            except OSError:
                continue
            dirs = []
            files = []
            for entry in entries:
                if entry.name.startswith(".") or entry.name in SKIPPED:
                    continue
                if entry.is_dir():
                    dirs.append(entry.name)
                elif entry.is_file():
                    files.append(entry.name)
            yield relative, dirs, files
            if level >= self._depth:
                continue
            for name in dirs:
                child = path / name
                real = os.path.realpath(child)
                if real in seen:
                    continue
                seen.add(real)
                pending.append((f"{relative}/{name}" if relative else name, child, level + 1))
