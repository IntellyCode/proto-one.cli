"""Fakes shared by the iWork tests: an app, a focus keeper and a Foundation module."""

from typing import Any

from jarvis.mac.iwork_documents import STATE


class FakeApp:
    """Stand-in for `IWorkApp` that answers each script from `replies` and records each call.

    Without a scripted `STATE` reply, the state shows the latest send as done.
    """

    def __init__(self, name: str, running: bool = True, replies: dict[str, str] | None = None):
        self.name = name
        self.bundle = f"com.apple.iWork.{name}"
        self._running = running
        self._replies = replies or {}
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self._sent = "gone"

    async def running(self) -> bool:
        """Returns the scripted state."""
        return self._running

    async def ask(self, script: str, *args: str) -> str:
        """Records the call and returns the reply for `script`, or an empty string."""
        self.calls.append((script, args))
        if script == STATE and STATE not in self._replies:
            return self._sent
        return self._replies.get(script, "")

    async def send(self, script: str, *args: str) -> str:
        """Records the AppleScript call; a save or close shows as done in the next state."""
        self.calls.append((script, args))
        if len(args) == 3 and args[1] in ("save", "save_in", "close"):
            _, mode, target = args
            self._sent = "gone" if mode == "close" else f"false\t{target}"
            return "sent"
        return self._replies.get(script, "")


class FakeKeeper:
    """Stand-in for `FocusKeeper` that records each restore."""

    def __init__(self):
        self.restored: list[str] = []

    async def front(self) -> tuple[int, str]:
        """Returns a fixed front app."""
        return 1, "com.apple.Terminal"

    async def restore(self, before: tuple[int, str] | None, app_bundle: str) -> bool:
        """Records the app."""
        self.restored.append(app_bundle)
        return True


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
