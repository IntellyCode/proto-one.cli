import contextlib
import json
import os
import subprocess
import threading
from collections.abc import Callable
from typing import Any

from loguru import logger

from jarvis.helpers.helper_error import HelperError

READY_S = 10.0
CLOSE_S = 3.0
CHUNK = 65536
WAKE = b"\0"


class HelperProcess:
    """One run of a helper child: spec in, ready line, then events and wakes.

    `start` runs `command`, writes `spec` as one JSON line to the child's stdin and waits up to
    `READY_S` seconds for the first stdout line. The child's stderr is read by a daemon thread
    that logs each line at DEBUG as `Helper stderr: helper= pid= line=`. A `ready` line calls
    `on_ready(payload)` and starts the `helper-<name>` daemon thread; a `failed` line, an exit
    before the first line or a timeout raises `HelperError`, after the child has ended. The
    thread calls `on_wake()` once per read that holds the child's wake bytes, `on_event(payload)`
    per `event` line, logs each `error` line at ERROR and, when stdout ends, calls `on_exit(code)`
    unless `close` was called; `close` after an exit releases the pipes. `send` writes one JSON
    line to the child. `close` ends the child by closing its stdin, waits `CLOSE_S` seconds and
    kills it after that. The parent's pipes are non-inheritable, so a process that replaces
    itself closes them and the child ends on EOF.
    """

    def __init__(
        self,
        name: str,
        command: list[str],
        spec: dict[str, Any],
        on_ready: Callable[[dict[str, Any]], None],
        on_event: Callable[[dict[str, Any]], None],
        on_wake: Callable[[], None],
        on_exit: Callable[[int], None],
    ) -> None:
        self._name = name
        self._command = command
        self._spec = spec
        self._on_ready = on_ready
        self._on_event = on_event
        self._on_wake = on_wake
        self._on_exit = on_exit
        self._process: subprocess.Popen[bytes] | None = None
        self._buffer = b""
        self._thread: threading.Thread | None = None
        self._closing = False
        self._lock = threading.Lock()

    @property
    def pid(self) -> int:
        """The child's pid."""
        return self._process.pid

    def start(self) -> None:
        """Starts the child and returns once it reports ready."""
        self._process = process = subprocess.Popen(
            self._command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        threading.Thread(
            target=self._drain, args=(process,), name=f"helper-stderr-{self._name}", daemon=True
        ).start()
        self.send(self._spec)
        line = self._first_line(process)
        if line is None:
            self._end(process, kill=True)
            process.stdout.close()
            raise HelperError(f"{self._name} helper did not report ready within {READY_S:.0f} s")
        if not line:
            code = process.wait()
            self._end(process)
            process.stdout.close()
            raise HelperError(f"{self._name} helper exited with code {code}")
        reply = json.loads(line)
        if "ready" not in reply:
            self._end(process)
            process.stdout.close()
            raise HelperError(str(reply.get("failed") or reply.get("error")))
        self._on_ready(reply["ready"])
        self._thread = threading.Thread(
            target=self._read, args=(process,), name=f"helper-{self._name}", daemon=True
        )
        self._thread.start()

    def send(self, record: dict[str, Any]) -> None:
        """Writes `record` to the child as one line; a child that has gone drops it."""
        process = self._process
        if process is None:
            return
        with contextlib.suppress(OSError, ValueError):
            process.stdin.write((json.dumps(record) + "\n").encode())

    def close(self) -> None:
        """Ends the child and the reader thread and releases the pipes; later calls return."""
        self._closing = True
        with self._lock:
            process, self._process = self._process, None
        if process is None:
            return
        self._end(process)
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join()
        process.stdout.close()

    def _first_line(self, process: subprocess.Popen[bytes]) -> bytes | None:
        """Returns the child's first line, b"" at an early exit and None after `READY_S`."""
        lines: list[bytes] = []
        reader = threading.Thread(
            target=lambda: lines.append(self._next_line(process)),
            name=f"helper-ready-{self._name}",
            daemon=True,
        )
        reader.start()
        reader.join(READY_S)
        if reader.is_alive():
            process.kill()
            reader.join()
            return None
        return lines[0]

    def _next_line(self, process: subprocess.Popen[bytes]) -> bytes:
        while b"\n" not in self._buffer:
            chunk = os.read(process.stdout.fileno(), CHUNK)
            if not chunk:
                return b""
            self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line.replace(WAKE, b"")

    def _end(self, process: subprocess.Popen[bytes], kill: bool = False) -> None:
        with contextlib.suppress(OSError):
            process.stdin.close()
        if kill:
            process.kill()
        try:
            process.wait(CLOSE_S)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def _read(self, process: subprocess.Popen[bytes]) -> None:
        while True:
            if WAKE in self._buffer:
                self._buffer = self._buffer.replace(WAKE, b"")
                self._call(self._on_wake)
            self._dispatch()
            chunk = os.read(process.stdout.fileno(), CHUNK)
            if not chunk:
                break
            self._buffer += chunk
        code = process.wait()
        if not self._closing:
            self._call(self._on_exit, code)

    def _drain(self, process: subprocess.Popen[bytes]) -> None:
        with process.stderr as pipe:
            for line in iter(pipe.readline, b""):
                logger.debug(
                    "Helper stderr: helper={} pid={} line={!r}",
                    self._name,
                    process.pid,
                    line.decode(errors="replace").rstrip("\n"),
                )

    def _dispatch(self) -> None:
        *lines, self._buffer = self._buffer.split(b"\n")
        for line in lines:
            record = json.loads(line)
            if "event" in record:
                self._call(self._on_event, record["event"])
            elif "error" in record:
                logger.error("{} helper error: {}", self._name, record["error"])

    def _call(self, callback: Callable[..., None], *args: Any) -> None:
        try:
            callback(*args)
        except Exception:
            logger.exception("{} helper callback failed", self._name)
