import os
import textwrap
from pathlib import Path
from typing import NamedTuple

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from jarvis.atomic_write import atomic_write

HEADER = "# Your names and terms. Jarvis adds each correction at the end; the later entry wins.\n"


class LexiconEntry(BaseModel):
    """One canonical spelling with its mishearings.

    Attributes:
        term: The spelling Jarvis writes.
        kind: `name`, `term` or `phrase`, a label for the reader of the file.
        aliases: The misheard forms that read as `term`.
        blocked: The forms that stay as heard.
    """

    model_config = ConfigDict(extra="forbid")

    term: str
    kind: str = "term"
    aliases: list[str] = []
    blocked: list[str] = []

    @field_validator("aliases", "blocked", mode="before")
    @classmethod
    def empty(cls, value: list[str] | None) -> list[str]:
        """Reads a key left empty as no forms."""
        return value or []


class LexiconContents(NamedTuple):
    """What a lexicon file holds.

    Attributes:
        entries: The entries that read, in file order.
        faults: One line for each entry left out, with file and line.
        broken: Why the file is no list of entries, or None.
    """

    entries: list[LexiconEntry]
    faults: list[str]
    broken: str | None = None


class LexiconFile:
    """A YAML list of lexicon entries: the shipped `config/lexicon.yaml` and the owner's own.

    The file is read and added to; what stands in it stays byte for byte.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> LexiconContents:
        """Returns the file's contents, empty while the file is absent."""
        if not self.path.is_file():
            return LexiconContents([], [])
        try:
            contents, _ = self._parse(self.path.read_text(encoding="utf-8"))
        except (yaml.YAMLError, ValueError) as error:
            mark = getattr(error, "problem_mark", None)
            where = f" line {mark.line + 1}" if mark else ""
            why = getattr(error, "problem", None) or str(error)
            return LexiconContents([], [], f"{self.path}{where} cannot be read: {why}.")
        return contents

    def append(self, entry: LexiconEntry) -> str | None:
        """Adds `entry` at the end of the file, on the disk at return.

        Returns:
            None, or why the file takes no entry; the file then stays as it is.
        """
        contents = self.read()
        if contents.broken:
            return contents.broken
        new = not self.path.is_file()
        text = HEADER if new else self.path.read_text(encoding="utf-8")
        _, indent = self._parse(text)
        row = yaml.safe_dump(
            [entry.model_dump(exclude_defaults=True)], allow_unicode=True, sort_keys=False
        )
        added = ("" if text.endswith("\n") else "\n") + textwrap.indent(row, " " * indent)
        try:
            read_back = self._parse(text + added)[0].entries
        except (yaml.YAMLError, ValueError):
            read_back = []
        if read_back != [*contents.entries, entry]:
            return f"{self.path} takes no further entry: write it as one `- term:` line per entry."
        if new:
            atomic_write(self.path, text + added)
            return None
        with self.path.open("a", encoding="utf-8") as file:
            file.write(added)
            file.flush()
            os.fsync(file.fileno())
        return None

    def _parse(self, text: str) -> tuple[LexiconContents, int]:
        """Returns the contents of `text` and the column its entries start at.

        Raises:
            yaml.YAMLError: `text` is no YAML.
            ValueError: It is no list.
        """
        loader = yaml.SafeLoader(text)
        root = loader.get_single_node()
        if root is None:
            return LexiconContents([], []), 0
        if not isinstance(root, yaml.SequenceNode):
            raise ValueError("it holds no list of entries")
        entries: list[LexiconEntry] = []
        faults: list[str] = []
        for node in root.value:
            try:
                value = loader.construct_object(node, deep=True)
                entries.append(LexiconEntry.model_validate(value))
            except (yaml.YAMLError, ValueError) as error:
                line = node.start_mark.line + 1
                faults.append(f"{self.path} line {line} is left out: {_fault(error)}.")
        return LexiconContents(entries, faults), root.start_mark.column


def _fault(error: Exception) -> str:
    if not isinstance(error, ValidationError):
        return str(error).splitlines()[0]
    fault = error.errors()[0]
    key = ".".join(map(str, fault["loc"]))
    if fault["type"] == "extra_forbidden":
        return f"an entry has no key `{key}`"
    if not key:
        return "an entry starts with `term:`"
    return f"`{key}`: {fault['msg'].lower()}"
