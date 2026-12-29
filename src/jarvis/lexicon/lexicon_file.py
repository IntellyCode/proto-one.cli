import os
from pathlib import Path

import yaml
from pydantic import BaseModel, field_validator


class LexiconEntry(BaseModel):
    """One canonical spelling with its mishearings.

    Attributes:
        term: The spelling Jarvis writes.
        kind: `name`, `term` or `phrase`, a label for the reader of the file.
        aliases: The misheard forms that read as `term`.
        blocked: The forms that stay as heard.
    """

    term: str
    kind: str = "term"
    aliases: list[str] = []
    blocked: list[str] = []

    @field_validator("aliases", "blocked", mode="before")
    @classmethod
    def empty(cls, value: list[str] | None) -> list[str]:
        """Reads a key left empty as no forms."""
        return value or []


class LexiconFile:
    """A YAML list of lexicon entries: the shipped `config/lexicon.yaml` and the owner's own."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> list[LexiconEntry]:
        """Returns the entries, none while the file is absent.

        Raises:
            ValueError: The file is not a list of entries with a `term`.
        """
        if not self.path.is_file():
            return []
        try:
            entries = yaml.safe_load(self.path.read_text()) or []
            return [LexiconEntry.model_validate(entry) for entry in entries]
        except (yaml.YAMLError, ValueError, TypeError) as error:
            raise ValueError(f"{self.path} is not a list of lexicon entries: {error}") from error

    def write(self, entries: list[LexiconEntry]) -> None:
        """Replaces the file with `entries` in one atomic step."""
        rows = [entry.model_dump(exclude_defaults=True) for entry in entries]
        replace_text(self.path, yaml.safe_dump(rows, allow_unicode=True, sort_keys=False))


def replace_text(path: Path, text: str) -> None:
    """Writes `text` to `path` in one atomic step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(text)
    os.replace(partial, path)
