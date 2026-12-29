import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

MARKER = "JARVIS:"
REFUSED = "-1743"
_AUTOMATION = (
    "Automation of {name} for Terminal is off; the owner turns it on in System Settings, "
    "Privacy & Security, Automation."
)
_STARTING = "{name} is still starting; the request can run again in a moment."


def flag(value: bool | None) -> str:
    """Returns a switch as a script takes it in argv: "true", "false", or "" left as it is."""
    return "" if value is None else "true" if value else "false"


class ScriptedApp:
    """One app of the Mac, asked through AppleScript or JavaScript for Automation.

    `ask` is the whole of the common call. A script that refuses throws
    `JARVIS:<sentence>`, and the sentence reaches the model.

    Raises:
        AccessError: From `ask`, `visit`, `start` and `run`: the app misses its start deadline, or
            macOS refuses the automation.
        ValueError: From `ask` and `run`: the script threw a sentence.
        OsaError: From `ask` and `run`: any other script error.
    """

    def __init__(
        self,
        name: str,
        bundle: str,
        runner: OsaRunner,
        launcher: AppLauncher,
        keeper: FocusKeeper,
    ):
        """Names the app.

        Args:
            name: The app's name, as the refusals say it.
            bundle: Its bundle id.
            runner: Runs the scripts.
            launcher: Starts the app.
            keeper: Gives the front back.
        """
        self.name = name
        self.bundle = bundle
        self._runner = runner
        self._launcher = launcher
        self._keeper = keeper

    async def running(self) -> bool:
        """Returns whether the app runs, and leaves a closed app closed."""
        return await self._launcher.running(self.bundle)

    async def ask(self, script: str, *args: str, jxa: bool = False) -> str:
        """Runs `script` with `args` as its argv inside one `visit` and returns its output."""
        async with self.visit():
            return await self.run(script, *args, jxa=jxa)

    @asynccontextmanager
    async def visit(self) -> AsyncIterator[None]:
        """Holds several calls in one: a closed app starts hidden, and the front comes back.

        The app in front before the block is in front after it, however the block ends.
        """
        before = await self._keeper.front()
        try:
            await self.start()
            yield
        finally:
            await self._keeper.restore(before, self.bundle)

    async def start(self):
        """Starts a closed app hidden and waits until it runs; the front stays as it falls."""
        if not await self._launcher.ensure(self.bundle):
            raise AccessError(_STARTING.format(name=self.name))

    async def run(
        self, script: str, *args: str, jxa: bool = False, timeout_s: float | None = None
    ) -> str:
        """Runs `script` as it stands: the app starts and takes the front as the script says.

        `timeout_s` limits this call in seconds, the runner's limit when None.
        """
        call = self._runner.jxa if jxa else self._runner.applescript
        limit = {} if timeout_s is None else {"timeout_s": timeout_s}
        try:
            return await call(script, *args, **limit)
        except OsaError as error:
            text = str(error)
            if REFUSED in text:
                raise AccessError(_AUTOMATION.format(name=self.name)) from error
            if MARKER in text:
                line = re.sub(r"\s*\(-?\d+\)$", "", text.split(MARKER, 1)[1].strip())
                raise ValueError(line) from error
            raise
