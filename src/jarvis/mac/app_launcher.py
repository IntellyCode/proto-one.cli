import asyncio
import time
from collections.abc import Callable

from jarvis.mac.osa_runner import TIMEOUT_S, OsaRunner

RUNNING = "function run(a){return String(Application(a[0]).running())}"
POLL_S = 0.25
"""The seconds between two reads of an app's state."""


class AppLauncher:
    """Reads whether an app runs and launches it in the background.

    `running(bundle_id)` asks through JXA, which leaves a closed app closed. `ensure(bundle_id)`
    launches a closed app with `open -g -j` and reads its state every `poll_s` seconds until it
    runs or `deadline_s` seconds pass, and returns whether it runs.
    """

    def __init__(
        self,
        runner: OsaRunner,
        poll_s: float = POLL_S,
        deadline_s: float = TIMEOUT_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._runner = runner
        self._poll_s = poll_s
        self._deadline_s = deadline_s
        self._clock = clock

    async def running(self, bundle_id: str) -> bool:
        """Returns whether the app is running, read through JXA."""
        return await self._runner.jxa(RUNNING, bundle_id) == "true"

    async def ensure(self, bundle_id: str) -> bool:
        """Launches a closed app hidden and returns whether it runs within the deadline."""
        if await self.running(bundle_id):
            return True
        await self._runner.launch(bundle_id, hidden=True)
        end = self._clock() + self._deadline_s
        while self._clock() < end:
            if await self.running(bundle_id):
                return True
            await asyncio.sleep(self._poll_s)
        return False
