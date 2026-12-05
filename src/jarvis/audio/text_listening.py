import asyncio

from jarvis.contracts import ListenReason


class TextListening:
    """The listening gate of text mode, open for every typed line.

    `request_mute` records each reason in `requests`, in the order the replies ask for it; the
    gate itself stays open.
    """

    def __init__(self):
        self.requests: list[ListenReason] = []

    @property
    def muted(self) -> bool:
        """Returns False: the text gate stays open."""
        return False

    @property
    def woken_by_name(self) -> bool:
        """Returns False: typed lines reach the gate directly."""
        return False

    def request_mute(self, reason: ListenReason) -> None:
        """Records the reason of a mute request."""
        self.requests.append(reason)

    def set_owner_muted(self, muted: bool) -> None:
        """Keeps the gate open: typed lines always reach System 1."""

    async def run(self) -> None:
        """Waits until cancelled, as the voice listening port does."""
        await asyncio.Event().wait()
