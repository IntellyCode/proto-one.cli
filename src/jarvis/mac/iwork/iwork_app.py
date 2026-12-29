import asyncio
from contextlib import AbstractAsyncContextManager

from jarvis.mac.scripted_app import ScriptedApp

TIMEOUT_S = 120.0
"""The longest one iWork call takes, in seconds."""


class IWorkApp:
    """Pages, Keynote or Numbers, asked one script at a time.

    Each script takes the bundle id as its first argv. `run` and `run_applescript` start a closed
    app hidden and leave the front to the script; a call that may bring the app forward holds its
    scripts in `visit`.

    Raises:
        AccessError: The app misses its start deadline, or macOS refuses the automation.
        ValueError: The script refused with its sentence.
        OsaError: Any other script error.
    """

    def __init__(self, app: ScriptedApp, timeout_s: float = TIMEOUT_S):
        """Names the app and its limit.

        Args:
            app: The app.
            timeout_s: The longest one script takes, in seconds.
        """
        self.name = app.name
        self.bundle = app.bundle
        self._app = app
        self._timeout_s = timeout_s
        self._lock = asyncio.Lock()

    async def running(self) -> bool:
        """Returns whether the app runs, and leaves a closed app closed."""
        return await self._app.running()

    def visit(self) -> AbstractAsyncContextManager[None]:
        """As `ScriptedApp.visit`."""
        return self._app.visit()

    async def run(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Runs one JXA script with the bundle id and `args` as its argv; returns its output.

        `timeout_s` limits this call in seconds, the app's limit when None.
        """
        return await self._call(script, args, True, timeout_s)

    async def run_applescript(self, script: str, *args: str) -> str:
        """As `run`, for an AppleScript."""
        return await self._call(script, args, False, None)

    async def _call(
        self, script: str, args: tuple[str, ...], jxa: bool, timeout_s: float | None
    ) -> str:
        await self._app.start()
        async with self._lock:
            return await self._app.run(
                script, self.bundle, *args, jxa=jxa, timeout_s=timeout_s or self._timeout_s
            )
