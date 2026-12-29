from typing import Protocol


class ClipboardPort(Protocol):
    """The system clipboard."""

    def put(self, text: str) -> None:
        """Replaces the clipboard's contents with `text` as plain text."""
        ...
