import json
import os
import signal
import sys
import threading
import time
from collections.abc import Iterator
from typing import Any

FULL_PIPE_S = 0.001


class HelperChannel:
    """A helper process's side of the line protocol with Jarvis; it imports the standard library.

    The constructor ignores SIGINT, keeps a private copy of descriptor 1 for the protocol and
    points descriptor 1 at descriptor 2, so library prints reach the helper's log. `read_spec`
    returns the spec line Jarvis wrote first, `lines` yields the lines Jarvis sends after it,
    and `wait_closed` returns when Jarvis closes the helper's stdin. `ready`, `failed`, `event`
    and `error` each write one JSON line: `{"ready": {...}}`, `{"failed": text}`,
    `{"event": {...}}` and `{"error": text}`. `wake` writes one zero byte, which JSON lines
    never hold; it takes no lock and returns at once, so audio callbacks call it, and a full pipe
    drops the byte.
    """

    def __init__(self) -> None:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        self._out = os.dup(1)
        os.dup2(2, 1)
        os.set_blocking(self._out, False)
        self._lock = threading.Lock()

    def read_spec(self) -> dict[str, Any]:
        """Reads the spec line and returns it."""
        return json.loads(sys.stdin.readline())

    def lines(self) -> Iterator[str]:
        """Yields each line Jarvis sends until stdin reaches EOF."""
        yield from iter(sys.stdin.readline, "")

    def ready(self, **payload: Any) -> None:
        """Reports the helper ready, with `payload`."""
        self._write({"ready": payload})

    def failed(self, text: str) -> None:
        """Reports that the helper cannot start, with `text`."""
        self._write({"failed": text})

    def event(self, **payload: Any) -> None:
        """Reports one event, with `payload`."""
        self._write({"event": payload})

    def error(self, text: str) -> None:
        """Reports an error, with `text`; Jarvis logs it at ERROR."""
        self._write({"error": text})

    def wake(self) -> None:
        """Writes one wake byte; a full pipe drops it."""
        try:
            os.write(self._out, b"\0")
        except BlockingIOError:
            pass

    def wait_closed(self) -> None:
        """Returns when stdin reaches EOF."""
        sys.stdin.read()

    def _write(self, record: dict[str, Any]) -> None:
        data = (json.dumps(record) + "\n").encode()
        with self._lock:
            while data:
                try:
                    data = data[os.write(self._out, data) :]
                except BlockingIOError:
                    time.sleep(FULL_PIPE_S)
