from typing import Protocol


class CaretTyper(Protocol):
    """What the Mail and screen tools ask of the run's typer."""

    async def put(self, text: str, app: str) -> str:
        """Puts `text` into `app` and returns one line saying where it went."""
        ...

    async def put_front(self, text: str) -> str:
        """Puts `text` into the app in front and returns one line saying where it went."""
        ...

    async def copy(self, text: str) -> None:
        """Puts `text` on the clipboard."""
        ...
