import datetime
import re
from pathlib import Path
from typing import Literal

from jarvis.atomic_write import atomic_write
from jarvis.notes.essay import Essay
from jarvis.notes.essay_changes import closest, word_changes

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
    of `open`, `ready` or `closed`, and each save adds `versions/<name>/<stamp>.md`.

    The owner's editor can write a file back into a folder the essay has left, so a name can hold
    a copy in several folders. The essay is one of them: the closed copy, else the one that holds
    the latest version, else the one written last. A write keeps each copy whose text is in no
    version as `versions/<name>/<stamp>-owner.md`, byte for byte, before it replaces or removes
    it. Any bytes are read as text.

    Args:
        root: The interpretations folder.
    """

    def __init__(self, root: Path):
        self.root = root

    def names(self) -> list[str]:
        """Returns the name of every essay, once each, in order."""
        return sorted(
            {path.stem for folder in FOLDERS for path in (self.root / folder).glob("*.md")}
        )

    def copies(self, name: str) -> list[tuple[Folder, Path]]:
        """Returns the folder and path of each file of essay `name`, the essay's own first."""
        found = [
            (folder, path)
            for folder in FOLDERS
            if (path := self.root / folder / f"{name}.md").is_file()
        ]
        if len(found) < 2:
            return found
        latest = self._saved(name)[-1:]
        return sorted(
            found,
            key=lambda copy: (
                copy[0] != "closed",
                [self.body(_read(copy[1]))] != latest,
                -copy[1].stat().st_mtime,
            ),
        )

    def texts(self, name: str) -> dict[Folder, str]:
        """Returns the text of each file of essay `name` by folder, the essay's own first."""
        return {folder: _read(path) for folder, path in self.copies(name)}

    def essay(self, name: str) -> Essay | None:
        """Returns essay `name` without the owner's changes, or None while it is absent."""
        copies = self.copies(name)
        if not copies:
            return None
        folder, path = copies[0]
        text = _read(path)
        latest = self._versions(name, owner=False)
        if latest:
            written = datetime.datetime.strptime(VERSION.fullmatch(latest[-1].stem)[1], STAMP)
        else:
            written = datetime.datetime.fromtimestamp(path.stat().st_mtime)
        return Essay(
            name=name,
            folder=folder,
            title=text.split("\n", 1)[0].strip(),
            text=text,
            written=written,
            written_into=bool(self.written_into(name)),
        )

    def written_into(self, name: str) -> list[Path]:
        """Returns the files of essay `name` that hold words of the owner's, the essay's own first.

        The essay's own file holds them when it differs from the latest version, and another copy
        when it differs from every version. An essay without a version has none.
        """
        copies = self.copies(name)
        versions = self._versions(name, owner=False)
        if not (copies and versions):
            return []
        paths = [path for _, path in copies]
        own = [paths[0]] if self.body(_read(paths[0])) != self.body(_read(versions[-1])) else []
        if len(paths) == 1:
            return own
        saved = set(self._saved(name))
        return own + [path for path in paths[1:] if self.body(_read(path)) not in saved]

    def his_changes(self, name: str) -> str:
        """Returns the owner's words in the files of essay `name` as marked changes, one per line.

        The essay's own file is compared with the latest version, another copy with the version
        closest to it.
        """
        saved = self._saved(name)
        copies = self.copies(name)
        lines = []
        for path in self.written_into(name):
            text = self.body(_read(path))
            base = saved[-1] if path == copies[0][1] else closest(text, saved[::-1])
            lines += word_changes(base, text).splitlines()
        return "\n".join(dict.fromkeys(lines))

    def base_of(self, name: str, text: str, seen: str | None, others: list[str]) -> str:
        """Returns the text that the owner changed to get `text`.

        `seen` is the text a session last saw in the same file, None when it saw none there; the
        closest of the saved versions and of `others` stands in for it then.
        """
        if seen is not None:
            return self.body(seen)
        candidates = [self.body(other) for other in others] + self._saved(name)[::-1]
        return closest(self.body(text), candidates)

    def write(self, name: str, folder: Folder, text: str, stamp: str):
        """Writes live essay `name` into `folder` and removes its copies from the other folders.

        The owner's text that this replaces or removes is kept first, under `stamp`.
        """
        self._keep(name, stamp)
        atomic_write(self.root / folder / f"{name}.md", text)
        for other in FOLDERS:
            if other != folder:
                (self.root / other / f"{name}.md").unlink(missing_ok=True)

    def add_version(self, name: str, stamp: str, text: str) -> Path:
        """Writes a version of essay `name` at `stamp` and returns its path."""
        path = self._free_version(name, stamp, owner=False)
        atomic_write(path, text)
        return path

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

    def _keep(self, name: str, stamp: str):
        """Keeps each file of essay `name` whose text is in no version as an owner version."""
        kept = {
            self.body(_read(path))
            for owner in (False, True)
            for path in self._versions(name, owner)
        }
        for _, path in self.copies(name):
            text = self.body(_read(path))
            if text and text not in kept:
                atomic_write(self._free_version(name, stamp, owner=True), path.read_bytes())
                kept.add(text)

    def _saved(self, name: str) -> list[str]:
        """Returns the body of each saved version of essay `name`, oldest first."""
        return [self.body(_read(path)) for path in self._versions(name, owner=False)]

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


def _read(path: Path) -> str:
    """Returns the text of `path`, each byte that is no UTF-8 read as the replacement character."""
    return path.read_text(encoding="utf-8", errors="replace")
