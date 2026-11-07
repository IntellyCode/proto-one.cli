from typing import Protocol

from jarvis.contracts.records.bridge_snapshot import BridgeSnapshot


class BridgePort(Protocol):
    """The fast voice: lines prepared while the user speaks, handed out at commit."""

    def prefetch(self, snapshot: BridgeSnapshot) -> None:
        """Starts preparing the line for `snapshot`."""
        ...

    async def take(self, snapshot: BridgeSnapshot) -> str | None:
        """Returns the line for the user's final words in `snapshot`, or None without one."""
        ...

    async def lost(self, snapshot: BridgeSnapshot) -> str | None:
        """Returns a line saying the reply to `snapshot` lost its thread, or None."""
        ...

    def answered(self, line: str | None) -> bool:
        """Returns whether `line`, a taken line, is the whole reply to a social turn."""
        ...

    async def cancel(self) -> None:
        """Cancels a running prefetch."""
        ...
