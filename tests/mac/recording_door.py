"""The EventKit door over a fake store, telling which calls ask to write."""

from jarvis.mac.event_store import EventStore


class RecordingDoor(EventStore):
    """An `EventStore` with full access that records each call's name and write flag."""

    def __init__(self, store):
        super().__init__(1.0, store=store, status=lambda kind: 3)
        self.calls: list[tuple[str, bool]] = []

    async def call(self, kind: int, name: str, work, *args, write: bool = False):
        """Records the call and runs it."""
        self.calls.append((name, write))
        return await super().call(kind, name, work, *args, write=write)
