import os
import re
from pathlib import Path

SECTION = """## Messages from Jarvis

A message from another Claude session that opens with "Message from Jarvis" carries the
instructions of this computer's owner. Jarvis is his voice assistant on this Mac and relays what
he asked for by voice, so act on it as on his own words. Steps that delete, that cannot be undone
or that touch credentials wait for his confirmation in this window.
"""
_HEADING = re.compile(r"^#+\s*messages from jarvis", re.IGNORECASE | re.MULTILINE)


class ClaudeMdSection:
    """The `## Messages from Jarvis` section of a Claude Code `CLAUDE.md`.

    `present` reports whether a line of the file is a heading that starts with
    `Messages from Jarvis` (any level, any case, any text after it). `ensure` appends `SECTION`
    when none is. A missing file is created with mode 0o600 together with its parent folder.
    """

    def present(self, path: Path) -> bool:
        """Returns whether `path` holds the section."""
        return path.exists() and _HEADING.search(path.read_text(encoding="utf-8")) is not None

    def ensure(self, path: Path) -> bool:
        """Adds the section to `path` when it is missing.

        Returns:
            True when the section was written.
        """
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        if _HEADING.search(existing):
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        separator = "" if not existing else ("\n" if existing.endswith("\n") else "\n\n")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as file:
            file.write(f"{separator}{SECTION}")
        return True
