import asyncio
import os
import time
from pathlib import Path
from typing import Any

from jarvis.mac.app_launcher import POLL_S

DATALESS = 0x40000000
DOWNLOADING = "«{title}» is downloading from iCloud; books_read finishes once it arrives."
DOWNLOAD_S = 120.0
"""How long a read waits for a book iCloud keeps online only, in seconds."""


class BookFile:
    """Brings a book's file onto this Mac before it is read.

    `local(path, title)` returns at once for a file or package whose bytes are on disk. For one
    iCloud keeps online only, it starts the download through `foundation`'s file manager and
    checks every `poll_s` seconds; past `download_s` seconds it raises `TimeoutError` with the
    downloading line, and the download carries on. `online_only(path)` holds while iCloud keeps
    any of its bytes off this Mac.
    """

    def __init__(self, foundation: Any, poll_s: float = POLL_S, download_s: float = DOWNLOAD_S):
        self._foundation = foundation
        self._poll_s = poll_s
        self._download_s = download_s

    def online_only(self, path: Path) -> bool:
        """Returns whether iCloud keeps `path`, or a file of its package, online only."""
        return _dataless(path)

    async def local(self, path: Path, title: str):
        """Returns once the bytes of `path` are on disk."""
        if not _dataless(path):
            return
        url = self._foundation.NSURL.fileURLWithPath_(str(path))
        manager = self._foundation.NSFileManager.defaultManager()
        started, error = manager.startDownloadingUbiquitousItemAtURL_error_(url, None)
        if not started:
            raise RuntimeError(f"iCloud refused to download «{title}»: {error}.")
        deadline = time.monotonic() + self._download_s
        while _dataless(path):
            if time.monotonic() > deadline:
                raise TimeoutError(DOWNLOADING.format(title=title))
            await asyncio.sleep(self._poll_s)


def _dataless(path: Path) -> bool:
    """Returns whether `path`, or a file of the package it names, is online only."""
    paths = [path, *path.rglob("*")] if path.is_dir() else [path]
    return any(os.lstat(item).st_flags & DATALESS for item in paths)
