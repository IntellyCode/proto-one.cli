import datetime
import re
from pathlib import Path
from typing import Literal

from jarvis.atomic_write import atomic_write
from jarvis.notes.essay import Essay
from jarvis.notes.essay_changes import word_changes
from jarvis.notes.thread_folder import SLUG

Folder = Literal["open", "ready", "closed"]
FOLDERS: tuple[Folder, ...] = ("open", "ready", "closed")
STAMP = "%Y-%m-%d-%H%M%S"
VERSION = re.compile(r"(\d{4}-\d{2}-\d{2}-\d{6})(-owner)?(?:-(\d+))?")
"""A version's file name: its save time as `STAMP`, `-owner` for the owner's kept text, and a
counter from 2 when a second file shares the time."""
CLOSING = re.compile(r"\n*Closed \d{4}-\d{2}-\d{2}: [^\n]*\n*\Z")
"""The closing line at the end of a closed essay, with the newlines around it."""


class EssayFolder:
    """The files of the essays: their folders, their names, their versions and their closing line.

    `root` is `<data_dir>/memory/interpretations`. An essay is `<root>/<folder>/<name>.md` in one
    of `open`, `ready` or `closed`. Each save adds `versions/<name>/<stamp>.md`. A save or a close
    that replaces text the owner changed first keeps it as `versions/<name>/<stamp>-owner.md`.

    Args:
        root: The interpretations folder.
    """

    def __init__(self, root: Path):
        self.root = root

    def files(self, folder: Folder) -> list[Path]:
        """Returns the essay files of `folder` in name order."""
        return sorted((self.root / folder).glob("*.md"))

    def locate(self, name: str) -> tuple[Folder, Path] | None:
        """Returns the folder and path of essay `name`, or None when it is absent or not kebab."""
        if SLUG.match(name) is None:
            return None
        for folder in FOLDERS:
            path = self.root / folder / f"{name}.md"
            if path.is_file():
                return folder, path
        return None

    def live_text(self, name: str) -> str | None:
        """Returns the live text of essay `name`, or None while it is absent."""
        located = self.locate(name)
        return None if located is None else located[1].read_text(encoding="utf-8")

    def write(self, name: str, folder: Folder, text: str):
        """Writes live essay `name` into `folder` and removes its copies from the other folders."""
        atomic_write(self.root / folder / f"{name}.md", text)
        for other in FOLDERS:
            if other != folder:
                (self.root / other / f"{name}.md").unlink(missing_ok=True)

    def add_version(self, name: str, stamp: str, text: str) -> Path:
        """Writes a version of essay `name` at `stamp` and returns its path."""
        path = self._free_version(name, stamp, owner=False)
        atomic_write(path, text)
        return path

    def keep_owner_text(self, name: str, stamp: str):
        """Keeps the live text of essay `name` as an owner version when it differs from the latest.

        Nothing is written when the essay is absent or its text matches the latest version.
        """
        live = self.live_text(name)
        if live is None:
            return
        latest = self._versions(name, owner=False)
        previous = self.body(latest[-1].read_text(encoding="utf-8")) if latest else ""
        if self.body(live) == previous:
            return
        atomic_write(self._free_version(name, stamp, owner=True), self.body(live) + "\n")

    def essay(self, folder: Folder, path: Path) -> Essay:
        """Returns the essay at `path` in `folder`, read leniently: any text is an essay."""
        text = path.read_text(encoding="utf-8")
        latest = self._versions(path.stem, owner=False)
        if latest:
            written = datetime.datetime.strptime(VERSION.fullmatch(latest[-1].stem)[1], STAMP)
            changes = word_changes(
                self.body(latest[-1].read_text(encoding="utf-8")), self.body(text)
            )
        else:
            written = datetime.datetime.fromtimestamp(path.stat().st_mtime)
            changes = ""
        return Essay(
            name=path.stem,
            folder=folder,
            title=text.split("\n", 1)[0].strip(),
            text=text,
            written=written,
            his_changes=changes,
        )

    @staticmethod
    def body(text: str) -> str:
        """Returns `text` without its closing line and the newlines after its last word."""
        return CLOSING.sub("", text).rstrip()

    @staticmethod
    def closing_line(text: str) -> str:
        """Returns the last line of `text`, which holds a closed essay's closing line."""
        return text.rstrip().rsplit("\n", 1)[-1]

    @staticmethod
    def closed_text(text: str, day: datetime.date, reason: str) -> str:
        """Returns `text` with the closing line `Closed <day>: <reason>` as its last line."""
        return f"{text.rstrip()}\n\nClosed {day:%Y-%m-%d}: {' '.join(reason.split())}\n"

    def _versions(self, name: str, owner: bool) -> list[Path]:
        """Returns the owner-kept or the saved versions of essay `name`, oldest first."""
        paths = [
            path
            for path in (self.root / "versions" / name).glob("*.md")
            if (match := VERSION.fullmatch(path.stem)) and (match[2] is not None) == owner
        ]
        return sorted(paths, key=_version_key)

    def _free_version(self, name: str, stamp: str, owner: bool) -> Path:
        """Returns a free version path at `stamp`, with a counter when the time is taken."""
        folder = self.root / "versions" / name
        base = f"{stamp}-owner" if owner else stamp
        path = folder / f"{base}.md"
        counter = 2
        while path.exists():
            path = folder / f"{base}-{counter}.md"
            counter += 1
        return path


def _version_key(path: Path) -> tuple[str, int]:
    """Returns the save time and counter of a version file, the counter 1 when it has none."""
    match = VERSION.fullmatch(path.stem)
    return match[1], int(match[3] or 1)
