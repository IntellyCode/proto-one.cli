import asyncio
import re
from collections.abc import Awaitable, Callable

from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

MARKER = "JARVIS:"

_AUTOMATION_MESSAGE = (
    "Automation of {name} for Terminal is off; the owner turns it on in System Settings, "
    "Privacy & Security, Automation."
)
_START_MESSAGE = "{name} is still starting; the call can run again in a moment."
TIMEOUT_S = 120.0
"""The longest one iWork call takes, in seconds."""


class IWorkApp:
    """Runs one script against Pages, Keynote or Numbers, one script at a time.

    `name` is the app's name and `bundle` its bundle id. `running()` reads whether the app runs
    and leaves a closed app closed. `ask(script, *args)` launches a closed app hidden, runs the
    JXA `script` with the bundle id as its first argv and `args` after it, and returns its
    stdout, each call within `timeout_s` seconds or the call's own limit; `send(script, *args)`
    runs an AppleScript the same way, the form of the Keynote slide move. A script throws
    `Error("JARVIS:<line>")` to answer with `ValueError(<line>)`; a refused automation raises
    `AccessError` naming the grant.
    """

    def __init__(
        self, runner: OsaRunner, launcher: AppLauncher, name: str, timeout_s: float = TIMEOUT_S
    ):
        self.name = name
        self.bundle = f"com.apple.iWork.{name}"
        self._runner = runner
        self._launcher = launcher
        self._timeout_s = timeout_s
        self._lock = asyncio.Lock()

    async def running(self) -> bool:
        """Returns whether the app runs."""
        return await self._launcher.running(self.bundle)

    async def ask(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Runs one JXA script with the bundle id and `args` as its argv and returns its stdout.

        `timeout_s` names the limit for this call, `timeout_s` of the instance by default.
        """
        return await self._run(self._runner.jxa, script, args, timeout_s)

    async def send(self, script: str, *args: str) -> str:
        """Runs one AppleScript with the bundle id and `args` as its argv and returns its stdout."""
        return await self._run(self._runner.applescript, script, args, None)

    async def _run(
        self,
        call: Callable[..., Awaitable[str]],
        script: str,
        args: tuple[str, ...],
        timeout_s: float | None,
    ) -> str:
        if not await self._launcher.ensure(self.bundle):
            raise AccessError(_START_MESSAGE.format(name=self.name))
        try:
            async with self._lock:
                return await call(
                    script, self.bundle, *args, timeout_s=timeout_s or self._timeout_s
                )
        except OsaError as error:
            text = str(error)
            if "-1743" in text:
                raise AccessError(_AUTOMATION_MESSAGE.format(name=self.name)) from error
            if MARKER in text:
                line = re.sub(r"\s*\(-?\d+\)$", "", text.split(MARKER, 1)[1].strip())
                raise ValueError(line) from error
            raise
