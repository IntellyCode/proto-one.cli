from collections.abc import Awaitable, Callable

from jarvis.mac.osa_runner import OsaRunner

ACTIVATE = """on run argv
	tell application id (item 1 of argv) to activate
	return "ok"
end run"""


class AppFront:
    """Brings the window Jarvis worked in for an app to the front of the screen.

    `bundles` maps an app's name to its bundle id; such an app activates with its front window,
    launching when closed. `own_windows` maps a name to the call that raises the very window
    Jarvis worked in, for Safari and Terminal. `show(app)` matches the name without regard to
    case, and `names()` lists the apps it serves.
    """

    def __init__(
        self,
        runner: OsaRunner,
        bundles: dict[str, str],
        own_windows: dict[str, Callable[[], Awaitable[None]]],
    ):
        self._runner = runner
        self._bundles = bundles
        self._own_windows = own_windows

    def names(self) -> list[str]:
        """Returns the names of the apps `show` serves."""
        return sorted([*self._bundles, *self._own_windows])

    async def show(self, app: str) -> str:
        """Brings the window Jarvis worked in for `app` forward and returns the app's name."""
        name = next((item for item in self.names() if item.lower() == app.strip().lower()), None)
        if name is None:
            raise ValueError(f"show_app serves {', '.join(self.names())}; '{app}' is none of them.")
        if name in self._own_windows:
            await self._own_windows[name]()
        else:
            await self._runner.applescript(ACTIVATE, self._bundles[name])
        return name
