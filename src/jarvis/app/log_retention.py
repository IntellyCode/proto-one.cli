import time
from pathlib import Path

from jarvis.app.log_rotation import MEGABYTE

DAY_S = 86_400.0


class LogRetention:
    """Deletes old log files and trims the log folder to its size budget.

    `sweep` runs over every regular file of `folder`, oldest first. A file whose last write is
    older than `keep_days` is deleted, then, while the folder holds more than `max_total_mb`, the
    oldest file is deleted. Files named in `live_names` are never deleted. Loguru calls the
    instance after each rotation with the files of its sink, and the instance sweeps the folder.
    """

    def __init__(
        self, folder: Path, keep_days: int, max_total_mb: int, live_names: frozenset[str]
    ):
        self._folder = folder
        self._keep_s = keep_days * DAY_S
        self._budget = max_total_mb * MEGABYTE
        self._live = live_names

    def __call__(self, _logs: set[str]) -> None:
        """Sweeps the folder; loguru passes the files of its sink, which the sweep covers."""
        self.sweep()

    def sweep(self) -> None:
        """Deletes the files past their age, then the oldest until the folder fits its budget."""
        entries = []
        for path in self._folder.iterdir():
            if path.is_file():
                stat = path.stat()
                entries.append((stat.st_mtime, stat.st_size, path))
        entries.sort(key=lambda entry: entry[0])
        cutoff = time.time() - self._keep_s
        kept = []
        for mtime, size, path in entries:
            if mtime < cutoff and path.name not in self._live:
                self._delete(path)
            else:
                kept.append((size, path))
        total = sum(size for size, _ in kept)
        for size, path in kept:
            if total <= self._budget:
                break
            if path.name not in self._live:
                self._delete(path)
                total -= size

    @staticmethod
    def _delete(path: Path) -> None:
        path.unlink(missing_ok=True)
