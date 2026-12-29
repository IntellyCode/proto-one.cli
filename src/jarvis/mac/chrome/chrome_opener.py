import asyncio
import os
import pwd
import time
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.chrome.chrome_bridge import ChromeBridge
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

HOST = "chrome-native-host"
BRIDGE_ROOT = Path("/tmp")
BRIDGE_DIR = BRIDGE_ROOT / f"claude-mcp-browser-bridge-{pwd.getpwuid(os.getuid()).pw_name}"
LAUNCH = 'function run(a){Application(a[0]).launch();return "ok"}'
BUNDLE = "com.google.Chrome"
"""The app Jarvis drives."""

READY_S = 20.0
"""The longest the wait for Chrome's extension takes, in seconds."""


class ChromeOpener:
    """Opens Chrome in the background before a browser call and waits for its extension.

    `ready()` returns True at once when Chrome runs and a live native host of the Claude in
    Chrome extension has its socket in the socket directory. A closed Chrome is launched through
    `LAUNCH` with `bundle` after `keeper.front()` records the app in front; AppleScript's
    `launch` opens the app in the background. The wait lasts up to `deadline_s` seconds with a
    state read every `poll_s`, and `keeper.restore` gives the front back to `before` after it,
    whatever the outcome, an error and a cancellation included. After the socket appears, the
    wait continues until `bridge` lists the local browser, the condition the CLI's browser tools
    connect on, within the same deadline. Concurrent calls share one launch under a lock. The
    socket directory follows the bundled CLI's pattern over the account name.
    """

    def __init__(
        self,
        runner: OsaRunner,
        launcher: AppLauncher,
        keeper: FocusKeeper,
        bundle: str,
        poll_s: float,
        deadline_s: float,
        sockets: Path,
        bridge: ChromeBridge,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._runner = runner
        self._launcher = launcher
        self._keeper = keeper
        self._bundle = bundle
        self._poll_s = poll_s
        self._deadline_s = deadline_s
        self._sockets = sockets
        self._bridge = bridge
        self._clock = clock
        self._lock = asyncio.Lock()

    async def ready(self) -> bool:
        """Opens Chrome when the extension is absent and returns whether its bridge is ready."""
        async with self._lock:
            if await self._connected():
                return True
            started = self._clock()
            before = await self._keeper.front()
            ready = False
            socket_s = 0.0
            try:
                await self._runner.jxa(LAUNCH, self._bundle)
                end = started + self._deadline_s
                while self._clock() < end:
                    if await self._connected():
                        socket_s = self._clock() - started
                        ready = await self._bridge.listed(end - self._clock())
                        break
                    await asyncio.sleep(self._poll_s)
            finally:
                await self._keeper.restore(before, self._bundle)
            if ready:
                total = self._clock() - started
                logger.info(
                    "Chrome ready in {:.1f} s (socket {:.1f} s, bridge {:.1f} s)",
                    total,
                    socket_s,
                    total - socket_s,
                )
            else:
                logger.warning("Chrome not ready after {:.0f} s", self._deadline_s)
            return ready

    async def _connected(self) -> bool:
        if not await self._launcher.running(self._bundle):
            return False
        try:
            pids = await self._runner.run("pgrep", "-f", HOST)
        except OsaError:
            return False
        return any((self._sockets / f"{pid}.sock").exists() for pid in pids.split())
