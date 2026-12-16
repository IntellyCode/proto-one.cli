import datetime
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

THREADS = "threads/"
FOLDERS = ("open", "closed")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ADDRESS = re.compile(r"^threads/(open|closed)/([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")


class Thread(BaseModel):
    """One thread of the memory folder: a subject the owner discussed, with its folder and text.

    `changed` is the local date its file last changed.
    """

    slug: str
    folder: Literal["open", "closed"]
    text: str
    changed: datetime.date


class ThreadFolder:
    """The threads of the memory folder, one file each under `open/` or `closed/`.

    `root` is `<data_dir>/memory/threads`. A thread is `<root>/<folder>/<slug>.md`, its slug in
    kebab case and unique across both folders. The first line of a thread's text is its
    summary. `index` lists the threads by slug and summary, open threads first. Every write
    replaces its file atomically.

    Args:
        root: The threads folder.
    """

    def __init__(self, root: Path):
        self.root = root

    def threads(self) -> list[Thread]:
        """Returns every thread, open threads first, each folder in slug order."""
        return [
            _thread(path, folder)
            for folder in FOLDERS
            for path in sorted((self.root / folder).glob("*.md"))
        ]

    def thread(self, slug: str) -> Thread | None:
        """Returns thread `slug` from whichever folder holds it.

        Returns None while the thread is absent or `slug` is not kebab case.
        """
        if SLUG.match(slug) is None:
            return None
        for folder in FOLDERS:
            path = self._path(folder, slug)
            if path.is_file():
                return _thread(path, folder)
        return None

    def index(self) -> str:
        """Returns one line `- <slug>: <first line>` per thread, open threads first."""
        return "\n".join(
            f"- {thread.slug}: {(thread.text.strip().splitlines() or [''])[0]}"
            for thread in self.threads()
        )

    def create(self, folder: str, slug: str, text: str) -> bool:
        """Writes a new thread `slug` with `text` into `folder`.

        Returns:
            True when the thread is written; False, with nothing written, when `slug` exists in
            either folder.

        Raises:
            ValueError: `folder` is not `open` or `closed`, or `slug` is not kebab case.
        """
        self._check(folder, slug)
        if self.thread(slug) is not None:
            return False
        _replace(self._path(folder, slug), text)
        return True

    def replace(self, slug: str, folder: str, text: str):
        """Writes `text` as thread `slug` in `folder` and removes its copy from the other folder.

        Raises:
            ValueError: `folder` is not `open` or `closed`, `slug` is not kebab case, or the
                thread is absent.
        """
        self._check(folder, slug)
        if self.thread(slug) is None:
            raise ValueError(f"Thread {slug} is absent; nothing to replace")
        other = next(name for name in FOLDERS if name != folder)
        _replace(self._path(folder, slug), text)
        self._path(other, slug).unlink(missing_ok=True)

    @staticmethod
    def address(path: str) -> tuple[str, str]:
        """Returns the folder and slug of the reply path `threads/<folder>/<slug>.md`.

        Raises:
            ValueError: `path` is not a thread path.
        """
        match = ADDRESS.match(path)
        if match is None:
            raise ValueError(f"{path!r} is not a thread path")
        return match[1], match[2]

    def _path(self, folder: str, slug: str) -> Path:
        return self.root / folder / f"{slug}.md"

    def _check(self, folder: str, slug: str):
        if folder not in FOLDERS:
            raise ValueError(f"{folder!r} is not a thread folder")
        if SLUG.match(slug) is None:
            raise ValueError(f"{slug!r} is not a thread slug")


def _thread(path: Path, folder: Literal["open", "closed"]) -> Thread:
    return Thread(
        slug=path.stem,
        folder=folder,
        text=path.read_text(),
        changed=datetime.date.fromtimestamp(path.stat().st_mtime),
    )


def _replace(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(text)
    os.replace(partial, path)
