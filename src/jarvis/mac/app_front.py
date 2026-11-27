from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.osa_runner import OsaRunner
from jarvis.mac.safari_app import SafariApp
from jarvis.mac.terminal_app import TerminalApp

ACTIVATE = """on run argv
	tell application id (item 1 of argv) to activate
	return "ok"
end run"""


class AppFront:
    """Brings the window Jarvis worked in for an app to the front of the screen.

    `bundles` maps each app's name to its bundle id. `show(app)` matches the name without regard
    to case: Safari raises Jarvis's own window and activates Safari, Terminal raises the window
    Jarvis last opened or entered a line in and activates Terminal, and every other app in
    `bundles` activates with its front window. An app that is closed raises `ValueError`.
    `names()` lists the apps `show` serves.
    """

    def __init__(
        self,
        runner: OsaRunner,
        launcher: AppLauncher,
        bundles: dict[str, str],
        safari: SafariApp | None,
        terminal: TerminalApp | None,
    ):
        self._runner = runner
        self._launcher = launcher
        self._bundles = bundles
        self._safari = safari
        self._terminal = terminal

    def names(self) -> list[str]:
        """Returns the names of the apps `show` serves."""
        extra = [
            name
            for name, app in (("Safari", self._safari), ("Terminal", self._terminal))
            if app is not None
        ]
        return sorted([*self._bundles, *extra])

    async def show(self, app: str) -> str:
        """Brings the window Jarvis worked in for `app` forward and returns the app's name."""
        name = next((item for item in self.names() if item.lower() == app.strip().lower()), None)
        if name is None:
            raise ValueError(f"show_app serves {', '.join(self.names())}; '{app}' is none of them.")
        if name == "Safari" and self._safari is not None:
            await self._safari.raise_own()
        elif name == "Terminal" and self._terminal is not None:
            await self._terminal.raise_last()
        else:
            bundle = self._bundles[name]
            if not await self._launcher.running(bundle):
                raise ValueError(f"{name} is closed; there is no window to show.")
            await self._runner.applescript(ACTIVATE, bundle)
        return name
