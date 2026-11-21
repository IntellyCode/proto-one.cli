from typing import Any


class FrontApp:
    """Reads the running app that owns the frontmost on-screen window.

    `apps` is `AppKit` and `quartz` is `Quartz`. The window list is read live from the window
    server on every call.
    """

    def __init__(self, apps: Any, quartz: Any):
        self._apps = apps
        self._quartz = quartz

    def current(self) -> Any:
        """Returns the running app that owns the frontmost layer-0 window, or None."""
        quartz = self._quartz
        windows = quartz.CGWindowListCopyWindowInfo(
            quartz.kCGWindowListOptionOnScreenOnly | quartz.kCGWindowListExcludeDesktopElements,
            quartz.kCGNullWindowID,
        )
        for window in windows:
            if window.get(quartz.kCGWindowLayer) == 0:
                pid = window[quartz.kCGWindowOwnerPID]
                return self._apps.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        return None
