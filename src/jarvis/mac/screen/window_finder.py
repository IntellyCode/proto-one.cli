import asyncio
from typing import Any

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.screen.window_info import WindowInfo

MIN_SIDE = 40


class WindowFinder:
    """Finds the front app's front window.

    The first on-screen window of layer 0 that the front process owns, at least 40 points on
    each side. The `WindowInfo` carries the window's layer, sharing state and on-screen flag.
    `front()` returns None when the front
    process is unknown, and a `WindowInfo` with no window number when the front app shows no
    window.
    """

    def __init__(self, keeper: FocusKeeper, quartz: Any):
        self._keeper = keeper
        self._quartz = quartz

    async def front(self) -> WindowInfo | None:
        """Returns the front app's front window, or None when the front process is unknown."""
        front = await self._keeper.front()
        if front is None:
            return None
        pid, bundle_id = front
        quartz = self._quartz
        windows = (
            await asyncio.to_thread(
                quartz.CGWindowListCopyWindowInfo,
                quartz.kCGWindowListOptionOnScreenOnly | quartz.kCGWindowListExcludeDesktopElements,
                quartz.kCGNullWindowID,
            )
            or []
        )
        for entry in windows:
            if entry.get(quartz.kCGWindowOwnerPID) != pid:
                continue
            if entry.get(quartz.kCGWindowLayer) != 0:
                continue
            bounds = entry[quartz.kCGWindowBounds]
            if bounds["Width"] < MIN_SIDE or bounds["Height"] < MIN_SIDE:
                continue
            return WindowInfo(
                app=entry.get(quartz.kCGWindowOwnerName) or bundle_id,
                bundle_id=bundle_id,
                pid=pid,
                title=entry.get(quartz.kCGWindowName) or "",
                window_id=int(entry[quartz.kCGWindowNumber]),
                bounds=(bounds["X"], bounds["Y"], bounds["Width"], bounds["Height"]),
                layer=entry.get(quartz.kCGWindowLayer),
                sharing=entry.get(quartz.kCGWindowSharingState),
                on_screen=entry.get(quartz.kCGWindowIsOnscreen),
            )
        return WindowInfo(
            app=bundle_id,
            bundle_id=bundle_id,
            pid=pid,
            title="",
            window_id=None,
            bounds=None,
        )
