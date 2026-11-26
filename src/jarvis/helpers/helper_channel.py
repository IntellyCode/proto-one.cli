import json
import os
import signal
import sys
import threading
from collections.abc import Callable
from typing import Any


class HelperChannel:
    """A helper process's side of the line protocol with Jarvis; it imports the standard library.

    The constructor ignores SIGINT, keeps a private line-buffered copy of descriptor 1 for the
    protocol and points descriptor 1 at descriptor 2, so library prints reach the helper's log.
    `read_spec` returns the spec line Jarvis wrote first. `ready`, `failed`, `event` and `error`
    each write one JSON line: `{"ready": {...}}`, `{"failed": text}`, `{"event": {...}}` and
    `{"error": text}`. `wake` writes one byte to the wake descriptor named in the spec and takes
    no lock, so audio callbacks call it; a full pipe drops the byte. `wait_closed` returns when
    Jarvis closes the helper's stdin and calls `on_command(command)` with each JSON line Jarvis
    sends before that.
    """

    def __init__(self) -> None:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        self._out = os.fdopen(os.dup(1), "w", buffering=1)
        os.dup2(2, 1)
        self._lock = threading.Lock()
        self._wake = -1

    def read_spec(self) -> dict[str, Any]:
        """Reads the spec line and returns it; a `wake` entry becomes a non-blocking descriptor."""
        spec = json.loads(sys.stdin.readline())
        if "wake" in spec:
            self._wake = spec["wake"]
            os.set_blocking(self._wake, False)
        return spec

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
            os.write(self._wake, b"\0")
        except BlockingIOError:
            pass

    def wait_closed(self, on_command: Callable[[dict[str, Any]], None] | None = None) -> None:
        """Returns when stdin reaches EOF, calling `on_command` with each line's JSON on the way."""
        for line in sys.stdin:
            if on_command is not None:
                on_command(json.loads(line))

    def _write(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._out.write(json.dumps(record) + "\n")
            self._out.flush()
