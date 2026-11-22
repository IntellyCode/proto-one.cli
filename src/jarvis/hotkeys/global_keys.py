import asyncio
import json
import sys
import time
from pathlib import Path

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.contracts.events.stop_requested import StopRequested


class GlobalKeys:
    """Runs the hot-key helper process and turns its key lines into events.

    The helper writes `{"key": name}` per press. `interrupt` publishes `StopRequested` with
    source `hotkey` and `mute` publishes `MuteToggleRequested`. `start` launches the helper;
    `close` ends it by closing its stdin, and the helper also ends with Jarvis. The helper's
    stderr goes to `log_path`.
    """

    def __init__(self, bus: EventBus, command: list[str], log_path: Path) -> None:
        self._bus = bus
        self._command = command
        self._log_path = log_path
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None

    @staticmethod
    def host_command(keys: dict[str, str]) -> list[str]:
        """Returns the command line that runs the helper on `keys` (name to combination)."""
        return [
            sys.executable,
            "-m",
            "jarvis.hotkeys.hotkey_host",
            *[f"{name}={combo}" for name, combo in keys.items()],
        ]

    async def start(self) -> None:
        """Launches the helper and starts reading its lines."""
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        with self._log_path.open("a") as log_file:
            self._process = await asyncio.create_subprocess_exec(
                *self._command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=log_file,
            )
        self._reader = asyncio.create_task(self._read(self._process), name="global_keys")
        logger.info("Global keys started (pid {})", self._process.pid)

    async def close(self) -> None:
        """Ends the helper and the reader; later calls return."""
        process, self._process = self._process, None
        if process is None:
            return
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 5.0)
        except TimeoutError:
            process.kill()
            await process.wait()
        if self._reader is not None:
            await self._reader

    async def _read(self, process: asyncio.subprocess.Process) -> None:
        while line := await process.stdout.readline():
            match json.loads(line).get("key"):
                case "interrupt":
                    self._bus.publish(StopRequested(ts=time.time(), source="hotkey"))
                case "mute":
                    self._bus.publish(MuteToggleRequested(ts=time.time()))
                case other:
                    logger.warning("Global keys reported an unknown key {!r}", other)
        if self._process is process:
            logger.warning("Global keys helper ended")
