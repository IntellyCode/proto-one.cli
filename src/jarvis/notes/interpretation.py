import contextlib
import datetime
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from jarvis.notes.thread_folder import SUMMARY, section_body

Folder = Literal["open", "ready", "closed"]
FOLDERS: tuple[Folder, ...] = ("open", "ready", "closed")
MINUTE = "%Y-%m-%d %H:%M"
WRITTEN = re.compile(r"^Written (\d{4}-\d{2}-\d{2} \d{2}:\d{2})$", re.MULTILINE)
"""The line that says when an interpretation was written."""


class Interpretation(BaseModel):
    """One interpretation file: the title, the `Written` line, `## Summary` and `## Interpretation`.

    Args:
        name: The kebab-case name, which is the file's stem.
        path: The file, in the folder `open`, `ready` or `closed`.
        text: The whole file.
        written: The local time of the `Written` line, or the file's modification time while the
            file holds no such line.
    """

    name: str
    path: Path
    text: str
    written: datetime.datetime

    @classmethod
    def read(cls, path: Path) -> "Interpretation":
        """Returns the interpretation in `path`.

        Each byte that is no UTF-8 is read as a replacement.
        """
        text = path.read_text(encoding="utf-8", errors="replace")
        written = None
        if (line := WRITTEN.search(text)) is not None:
            with contextlib.suppress(ValueError):
                written = datetime.datetime.strptime(line[1], MINUTE)
        if written is None:
            written = datetime.datetime.fromtimestamp(path.stat().st_mtime)
        return cls(name=path.stem, path=path, text=text, written=written)

    @property
    def folder(self) -> Folder:
        """Returns the folder the interpretation stands in."""
        return self.path.parent.name

    @property
    def closed(self) -> bool:
        """Returns whether the interpretation's subject is closed."""
        return self.folder == "closed"

    @property
    def waits_for_owner(self) -> bool:
        """Returns whether something is still the owner's to say."""
        return self.folder == "open"

    @property
    def title(self) -> str:
        """Returns the first line."""
        return self.text.split("\n", 1)[0].strip()

    @property
    def summary(self) -> str:
        """Returns the body of the `## Summary` section, or an empty string when it is absent."""
        return section_body(self.text, SUMMARY) or ""

    @property
    def closing_line(self) -> str:
        """Returns the last line.

        In a closed interpretation it says when and why it was closed.
        """
        return self.text.rstrip().rsplit("\n", 1)[-1]

    def closed_text(self, day: datetime.date, reason: str) -> str:
        """Returns the text with the closing line `Closed <day>: <reason>` as its last line."""
        return f"{self.text.rstrip()}\n\nClosed {day:%Y-%m-%d}: {' '.join(reason.split())}\n"


def compose(title: str, summary: str, text: str, written: datetime.datetime) -> str:
    """Returns the text of an interpretation file written at `written`."""
    return (
        f"{title.strip()}\nWritten {written:{MINUTE}}\n\n## Summary\n{summary.strip()}\n\n"
        f"## Interpretation\n{text.strip()}\n"
    )
