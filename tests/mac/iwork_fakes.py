"""Fakes shared by the iWork tests: an app and a Foundation module."""

from contextlib import asynccontextmanager
from typing import Any

from jarvis.mac.iwork.iwork_documents import SEND, STATE


class FakeApp:
    """Stand-in for `IWorkApp` that answers each script from `replies` and records each call.

    Without a scripted `STATE` reply, the state shows the latest `SEND` as done.
    """

    def __init__(self, name: str, running: bool = True, replies: dict[str, str] | None = None):
        self.name = name
        self.bundle = f"com.apple.iWork.{name}"
        self._running = running
        self._replies = replies or {}
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.visits = 0
        self._sent = "gone"

    async def running(self) -> bool:
        """Returns the scripted state."""
        return self._running

    @asynccontextmanager
    async def visit(self):
        """Counts the visit."""
        self.visits += 1
        yield

    async def run(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Records the call and returns the reply for `script`, or an empty string."""
        self.calls.append((script, args))
        if script == SEND:
            _, mode, target = args
            self._sent = "gone" if mode == "close" else f"false\t{target}"
            return "sent"
        if script == STATE and STATE not in self._replies:
            return self._sent
        return self._replies.get(script, "")

    async def run_applescript(self, script: str, *args: str) -> str:
        """Records the AppleScript call and returns the reply for `script`."""
        self.calls.append((script, args))
        return self._replies.get(script, "")


class FakeURL:
    """Stand-in for `NSURL` that keeps the path."""

    def __init__(self, path: str):
        self.path = path

    @classmethod
    def fileURLWithPath_(cls, path: str) -> "FakeURL":  # noqa: N802
        """Returns a URL of `path`."""
        return cls(path)


class FakeError:
    """Stand-in for `NSError`."""

    def localizedDescription(self) -> str:  # noqa: N802
        """Returns the reason."""
        return "the volume holds no Trash"


class FakeManager:
    """Stand-in for `NSFileManager` that records each path it moves to the Trash."""

    def __init__(self, moves: bool):
        self._moves = moves
        self.trashed: list[str] = []

    def trashItemAtURL_resultingItemURL_error_(  # noqa: N802
        self, url: FakeURL, result: Any, error: Any
    ) -> tuple[bool, Any, Any]:
        """Records the move, or answers the error when moves fail."""
        if not self._moves:
            return False, None, FakeError()
        self.trashed.append(url.path)
        return True, url, None


class FakeFoundation:
    """Stand-in for the Foundation module over one `FakeManager`."""

    def __init__(self, moves: bool = True):
        self.manager = FakeManager(moves)
        self.NSURL = FakeURL
        self.NSFileManager = self

    def defaultManager(self) -> FakeManager:  # noqa: N802
        """Returns the manager."""
        return self.manager
