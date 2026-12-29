from typing import Protocol


class Badge(Protocol):
    """The sign on screen that a transcription records."""

    async def start(self) -> None:
        """Readies the badge, hidden, and returns at once."""
        ...

    def state(self, name: str) -> None:
        """Shows `recording`, `finishing` or `pasted`, or hides the badge for `hidden`."""
        ...

    def level(self, rms: float) -> None:
        """Takes the level of one microphone block, 0 to 1 full scale."""
        ...

    async def close(self) -> None:
        """Ends the badge."""
        ...
