from typing import Any


class RunningApp:
    """Finds a running app by bundle id.

    `apps` is `AppKit`. The process table is read live on every call.
    """

    def __init__(self, apps: Any, bundle: str):
        self._apps = apps
        self._bundle = bundle

    def current(self) -> Any:
        """Returns the running app with the bundle id, or None."""
        found = self._apps.NSRunningApplication.runningApplicationsWithBundleIdentifier_(
            self._bundle
        )
        return found[0] if found else None
