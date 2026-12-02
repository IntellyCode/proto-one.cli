import contextlib
import json
import os
import select
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any

from loguru import logger

from jarvis.helpers.helper_error import HelperError

READY_S = 10.0
CLOSE_S = 3.0
CHUNK = 65536


class HelperProcess:
    """One run of a helper child: spec in, ready line, then events and wakes.

    `start` runs `command`, writes `spec` as one JSON line to the child's stdin and waits up to
    `READY_S` seconds for the first stdout line. The child's stderr is read by a daemon thread
    that logs each line at DEBUG as `Helper stderr: helper= pid= line=`. A
    `ready` line calls `on_ready(payload)` and starts the `helper-<name>` daemon thread; a
    `failed` line, an exit before the first line or a timeout raises `HelperError`, after the
    child has ended. With `wake` set, the spec carries `wake`, the descriptor of a pipe the child
    writes one byte to; the thread calls `on_wake()` per read. The thread calls `on_event(payload)`
    per `event` line, logs each `error` line at ERROR and, when stdout ends, calls `on_exit(code)`
    unless `close` was called; `close` after an exit releases the pipes. `close` ends the child by
    closing its stdin, waits `CLOSE_S` seconds and kills it after that. `send` writes one JSON
    line to the child's stdin after the spec. The parent's pipes are non-inheritable, so a
    process that replaces itself closes them and the child ends on EOF.
    """

    def __init__(
        self,
        name: str,
        command: list[str],
        spec: dict[str, Any],
        wake: bool,
        on_ready: Callable[[dict[str, Any]], None],
        on_event: Callable[[dict[str, Any]], None],
        on_wake: Callable[[], None],
        on_exit: Callable[[int], None],
    ) -> None:
        self._name = name
        self._command = command
        self._spec = spec
        self._wake = wake
        self._on_ready = on_ready
        self._on_event = on_event
        self._on_wake = on_wake
        self._on_exit = on_exit
        self._process: subprocess.Popen[bytes] | None = None
        self._wake_read = -1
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
        spec = dict(self._spec)
        pass_fds: tuple[int, ...] = ()
        wake_write = -1
        if self._wake:
            self._wake_read, wake_write = os.pipe()
            spec["wake"] = wake_write
            pass_fds = (wake_write,)
        try:
            self._process = subprocess.Popen(
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                pass_fds=pass_fds,
            )
        except BaseException:
            self._release(None)
            raise
        finally:
            if wake_write >= 0:
                os.close(wake_write)
        process = self._process
        threading.Thread(
            target=self._drain, args=(process,), name=f"helper-stderr-{self._name}", daemon=True
        ).start()
        with contextlib.suppress(BrokenPipeError):
            process.stdin.write((json.dumps(spec) + "\n").encode())
        line = self._first_line(process)
        if line is None:
            self._end(process, kill=True)
            self._release(process)
            raise HelperError(f"{self._name} helper did not report ready within {READY_S:.0f} s")
        if not line:
            code = process.wait()
            self._end(process)
            self._release(process)
            raise HelperError(f"{self._name} helper exited with code {code}")
        reply = json.loads(line)
        if "ready" not in reply:
            self._end(process)
            self._release(process)
            raise HelperError(str(reply.get("failed") or reply.get("error")))
        self._on_ready(reply["ready"])
        self._thread = threading.Thread(
            target=self._read, args=(process,), name=f"helper-{self._name}", daemon=True
        )
        self._thread.start()

    def send(self, command: dict[str, Any]) -> None:
        """Writes `command` as one JSON line to the child's stdin; an ended child drops it."""
        with self._lock:
            process = self._process
        if process is not None:
            with contextlib.suppress(OSError):
                process.stdin.write((json.dumps(command) + "\n").encode())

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
        self._release(process)

    def _first_line(self, process: subprocess.Popen[bytes]) -> bytes | None:
        deadline = time.monotonic() + READY_S
        while b"\n" not in self._buffer:
            remaining = deadline - time.monotonic()
            ready, _, _ = select.select([process.stdout], [], [], max(remaining, 0.0))
            if not ready:
                return None
            chunk = os.read(process.stdout.fileno(), CHUNK)
            if not chunk:
                return b""
            self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line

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

    def _release(self, process: subprocess.Popen[bytes] | None) -> None:
        if process is not None:
            process.stdout.close()
        if self._wake_read >= 0:
            os.close(self._wake_read)
            self._wake_read = -1

    def _read(self, process: subprocess.Popen[bytes]) -> None:
        watched = [process.stdout] + ([self._wake_read] if self._wake else [])
        while True:
            self._dispatch()
            ready, _, _ = select.select(watched, [], [])
            if self._wake_read in ready and not os.read(self._wake_read, CHUNK):
                watched.remove(self._wake_read)
            elif self._wake_read in ready:
                self._call(self._on_wake)
            if process.stdout in ready:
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
