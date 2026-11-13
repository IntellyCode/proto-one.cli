import fcntl
import os
import select
import signal
import struct
import subprocess
import termios
import threading
import time
from collections.abc import Callable
from pathlib import Path

from tools.send_mark import SendMark
from tools.transcript_recorder import TranscriptRecorder

READ_S = 0.05
POLL_S = 0.05


class PtySession:
    """Runs a command on a pseudo-terminal and reads its output as it arrives.

    `send_line` writes the text and submits it with a carriage return. `wait_for` watches a
    condition with a deadline and reports the process exit or the transcript tail when the
    condition fails. Every byte read goes to the transcript recorder.
    """

    def __init__(
        self,
        command: list[str],
        cwd: Path,
        transcript: TranscriptRecorder,
        *,
        cols: int,
        rows: int,
    ) -> None:
        self._command = command
        self._cwd = cwd
        self._transcript = transcript
        self._cols = cols
        self._rows = rows
        self._master: int | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._reader: threading.Thread | None = None
        self._closed = False

    def start(self) -> None:
        """Opens the pseudo-terminal and starts the process and its reader thread."""
        master, slave = os.openpty()
        size = struct.pack("HHHH", self._rows, self._cols, 0, 0)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, size)
        env = dict(os.environ) | {"TERM": "xterm-256color", "PROMPT_TOOLKIT_NO_CPR": "1"}
        self._process = subprocess.Popen(
            self._command,
            cwd=self._cwd,
            env=env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
            close_fds=True,
        )
        os.close(slave)
        self._master = master
        self._reader = threading.Thread(target=self._read, name="pty-reader", daemon=True)
        self._reader.start()

    def send_line(self, text: str, index: int) -> SendMark:
        """Writes `text` and submits it with a carriage return; returns the send clock."""
        mark = SendMark(index=index, mono=time.monotonic(), ts=time.time())
        os.write(self._master_fd(), (text + "\r").encode("utf-8"))
        return mark

    def send_eof(self) -> None:
        """Writes Ctrl-D, which the line interface reads as end of input."""
        os.write(self._master_fd(), b"\x04")

    def running(self) -> bool:
        """Whether the process is still running."""
        return self._process is not None and self._process.poll() is None

    def wait_for(self, check: Callable[[], bool], timeout: float, description: str) -> None:
        """Blocks until `check` holds, the process exits, or `timeout` seconds pass."""
        deadline = time.monotonic() + timeout
        while not check():
            if not self.running():
                raise RuntimeError(f"{description}: the process exited\n{self._tail()}")
            if time.monotonic() >= deadline:
                raise RuntimeError(f"{description} missing after {timeout} s\n{self._tail()}")
            time.sleep(POLL_S)

    def wait_exit(self, timeout: float) -> int:
        """Waits for the process to exit and returns its code."""
        if self._process is None:
            raise RuntimeError("the process has not started")
        return self._process.wait(timeout)

    def close(self) -> None:
        """Closes the terminal, stops the reader and reaps the process."""
        if self._closed:
            return
        self._closed = True
        if self._process is not None:
            self._signal(signal.SIGTERM)
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._signal(signal.SIGKILL)
                self._process.wait(timeout=5)
        if self._master is not None:
            os.close(self._master)
            self._master = None
        if self._reader is not None:
            self._reader.join(timeout=1)

    def _master_fd(self) -> int:
        if self._master is None:
            raise RuntimeError("the terminal is closed")
        return self._master

    def _signal(self, number: int) -> None:
        if self._process is not None and self._process.poll() is None:
            try:
                os.killpg(self._process.pid, number)
            except ProcessLookupError:
                return

    def _read(self) -> None:
        while True:
            fd = self._master
            if fd is None:
                return
            try:
                ready, _, _ = select.select([fd], [], [], READ_S)
            except (OSError, ValueError):
                return
            if not ready:
                if self._process is not None and self._process.poll() is not None:
                    return
                continue
            try:
                data = os.read(fd, 65536)
            except OSError:
                return
            if not data:
                return
            self._transcript.feed(data, time.monotonic(), time.time())

    def _tail(self) -> str:
        return "\n".join(self._transcript.text().splitlines()[-20:])
