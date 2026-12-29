import asyncio
import time
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.mac.osa_error import OsaError

TIMEOUT_S = 15.0
"""The longest one osascript call takes, in seconds."""


class OsaRunner:
    """Runs osascript and `open` as child processes, each within `timeout_s` seconds.

    `jxa(script, *args, timeout_s=...)` runs a JavaScript for Automation script,
    `applescript(script, *args, timeout_s=...)` an AppleScript, each with `args` as its argv,
    and returns stdout stripped. `launch(bundle_id, hidden)` opens an app in the background
    with `open -g`, hidden with `-j`. `run(*command, timeout_s=...)` runs any other fixed
    command and returns stdout stripped. `timeout_s` names the limit for that call and
    defaults to the instance's `timeout_s`. A child that outlives its limit is killed and
    `TimeoutError` raised with the command and its limit in seconds. A cancelled call kills its
    child and passes the cancellation on. A non-zero exit raises `OsaError` with its stderr.
    `--` follows the script, so every argument reaches the script as argv, a leading dash
    included.
    """

    def __init__(
        self,
        timeout_s: float = TIMEOUT_S,
        spawn: Callable[..., Awaitable[asyncio.subprocess.Process]] = (
            asyncio.create_subprocess_exec
        ),
    ):
        self._timeout_s = timeout_s
        self._spawn = spawn

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Runs `script` as JavaScript for Automation, with `args` as its argv.

        `timeout_s` names the limit for this call, defaulting to the instance's.
        """
        return await self.run(
            "osascript", "-l", "JavaScript", "-e", script, "--", *args, timeout_s=timeout_s
        )

    async def applescript(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Runs `script` as AppleScript, with `args` as its argv.

        `timeout_s` names the limit for this call, defaulting to the instance's.
        """
        return await self.run("osascript", "-e", script, "--", *args, timeout_s=timeout_s)

    async def launch(self, bundle_id: str, hidden: bool):
        """Launches `bundle_id` in the background, hidden when `hidden` is true."""
        await self.run("open", "-g", *(["-j"] if hidden else []), "-b", bundle_id)

    async def run(self, *command: str, timeout_s: float | None = None) -> str:
        """Runs a fixed command and returns its stdout stripped.

        `timeout_s` names the limit for this call, defaulting to the instance's.
        """
        timeout = self._timeout_s if timeout_s is None else timeout_s
        started = time.monotonic()
        process = await self._spawn(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise TimeoutError(f"{command[0]} ran past {timeout:g} s") from None
        except asyncio.CancelledError:
            process.kill()
            await process.wait()
            raise
        logger.debug(
            "OsaRunner run: command={} took_s={:.2f} exit={} timeout_s={:g}",
            command[0],
            time.monotonic() - started,
            process.returncode,
            timeout,
        )
        if process.returncode != 0:
            raise OsaError(stderr.decode().strip(), process.returncode)
        return stdout.decode().strip()
