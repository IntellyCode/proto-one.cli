from typing import Protocol


class Typer(Protocol):
    """Puts a transcription where the owner's cursor is."""

    async def paste(self, text: str) -> None:
        """Puts `text` in at the cursor once, whatever holds the focus."""
        ...
