from typing import Protocol


class Keys(Protocol):
    """Global keys that publish the owner's stop, mute and transcription requests on the bus."""

    async def start(self) -> None:
        """Registers the keys in the background and returns."""
        ...

    async def close(self) -> None:
        """Releases the keys; later calls return."""
        ...
