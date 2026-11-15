import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.panel.panel_command import PanelCommand
from jarvis.panel.panel_event import PanelEvent


class PanelClient:
    """Drives the panel helper process over its stdin and stdout.

    `send(op, **fields)` starts the helper when none runs, waits up to `start_s` for its `ready`,
    writes the command with the next `seq` and returns the answer with that `seq`, waiting up to
    `ack_s`. Commands wait for the answer side by side, so a command returns while an earlier slow
    one waits. `running` reports a helper process. A helper that misses a deadline is killed and
    the call raises `TimeoutError`; a helper that ends while a call waits makes the call raise
    `ConnectionError`; a call cancelled while its helper starts kills that helper. Each way the
    next `send` starts a fresh helper. A `closed` event calls `on_closed(panel, frame)`; a helper
    that ends calls `on_lost()`. The helper's stderr goes to `log_path`. `displays` holds the
    count the latest `ready` reported. `close` asks the helper to quit and kills it when it
    outlives `ack_s`.
    """

    def __init__(
        self,
        command: list[str],
        start_s: float,
        ack_s: float,
        log_path: Path,
        on_closed: Callable[[str, list[float]], None],
        on_lost: Callable[[], None],
    ):
        self._command = command
        self._start_s = start_s
        self._ack_s = ack_s
        self._log_path = log_path
        self._on_closed = on_closed
        self._on_lost = on_lost
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._waiting: dict[int, asyncio.Future[PanelEvent]] = {}
        self._seq = 0
        self._lock = asyncio.Lock()
        self.displays = 0

    @property
    def running(self) -> bool:
        """Reports whether a helper process runs."""
        return self._process is not None

    async def send(self, op: str, **fields: Any) -> PanelEvent:
        """Sends one command and returns the helper's answer.

        The helper starts first when none runs. `op` names the command and `fields` fill the
        rest of `PanelCommand`. The call waits up to `start_s` for a fresh helper's `ready` and
        up to `ack_s` for the answer. The start and the write run one command at a time; the
        wait for the answer runs beside the other commands, so a quick command returns while a
        slow one waits.
        """
        async with self._lock:
            if self._process is None:
                await self._start()
            process = self._process
            self._seq += 1
            seq = self._seq
            command = PanelCommand(op=op, seq=seq, **fields)
            future: asyncio.Future[PanelEvent] = asyncio.get_running_loop().create_future()
            self._waiting[seq] = future
            try:
                process.stdin.write((command.model_dump_json() + "\n").encode())
                await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as error:
                self._waiting.pop(seq, None)
                raise ConnectionError("The panel helper ended") from error
            except BaseException:
                self._waiting.pop(seq, None)
                raise
        try:
            return await asyncio.wait_for(future, self._ack_s)
        except TimeoutError:
            logger.warning("Panel helper missed {} s on {}; restarting it", self._ack_s, op)
            await self._kill(process)
            raise
        finally:
            self._waiting.pop(seq, None)

    async def close(self):
        """Asks the helper to quit and waits for it, killing it when it outlives `ack_s`."""
        process = self._process
        if process is None:
            return
        try:
            await self.send("quit")
        except (TimeoutError, ConnectionError):
            pass
        try:
            await asyncio.wait_for(process.wait(), self._ack_s)
        except TimeoutError:
            process.kill()
            await process.wait()
        if self._process is process:
            self._process = None
        reader = self._reader
        self._reader = None
        if reader is not None:
            reader.cancel()

    async def _start(self):
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        with self._log_path.open("a") as log_file:
            process = await asyncio.create_subprocess_exec(
                *self._command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=log_file,
            )
        self._process = process
        ready: asyncio.Future[PanelEvent] = asyncio.get_running_loop().create_future()
        self._waiting[0] = ready
        self._reader = asyncio.create_task(self._read(process))
        try:
            event = await asyncio.wait_for(ready, self._start_s)
        except TimeoutError:
            logger.warning("Panel helper missed {} s to start; restarting it", self._start_s)
            await self._kill(process)
            raise
        except asyncio.CancelledError:
            logger.info("Panel helper start cancelled; stopping it")
            await asyncio.shield(self._kill(process))
            raise
        finally:
            self._waiting.pop(0, None)
        self.displays = event.displays
        logger.info(
            "Panel helper started (pid {}, {} displays)", process.pid, self.displays
        )

    async def _read(self, process: asyncio.subprocess.Process):
        while line := await process.stdout.readline():
            event = PanelEvent.model_validate_json(line)
            if event.event == "closed":
                self._on_closed(event.panel, event.frame)
                continue
            future = self._waiting.get(event.seq)
            if future is not None and not future.done():
                future.set_result(event)
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(ConnectionError("The panel helper ended"))
        if self._process is process:
            self._process = None
            logger.info("Panel helper ended")
            self._on_lost()

    async def _kill(self, process: asyncio.subprocess.Process):
        if self._process is not process:
            return
        self._process = None
        process.kill()
        await process.wait()
        self._on_lost()
