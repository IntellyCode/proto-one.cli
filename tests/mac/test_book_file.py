# ruff: noqa: N802
from pathlib import Path

import pytest

from jarvis.mac.books import book_file
from jarvis.mac.books.book_file import BookFile


class FakeFoundation:
    """Stand-in for Foundation whose download start lands the file when `lands` holds."""

    def __init__(self, online: set[Path], lands: bool):
        self.started: list[str] = []
        self.NSURL = self
        self.NSFileManager = self
        self._online = online
        self._lands = lands

    def fileURLWithPath_(self, path: str) -> str:
        """Returns `path` as the URL."""
        return path

    def defaultManager(self) -> "FakeFoundation":
        """Returns itself as the file manager."""
        return self

    def startDownloadingUbiquitousItemAtURL_error_(self, url: str, error: None):
        """Records the start and lands the file when `lands` holds."""
        self.started.append(url)
        if self._lands:
            self._online.discard(Path(url))
        return True, None


async def test_an_online_only_file_downloads_once_and_a_stuck_one_times_out(
    tmp_path: Path, monkeypatch
):
    path = tmp_path / "Book.pdf"
    online = {path}
    monkeypatch.setattr(book_file, "_dataless", lambda item: item in online)
    foundation = FakeFoundation(online, lands=True)
    await BookFile(foundation, 0.01, 1.0).local(path, "Book")
    await BookFile(foundation, 0.01, 1.0).local(path, "Book")
    assert foundation.started == [str(path)]
    online.add(path)
    with pytest.raises(TimeoutError, match="«Book» is downloading from iCloud"):
        await BookFile(FakeFoundation(online, lands=False), 0.01, 0.05).local(path, "Book")
