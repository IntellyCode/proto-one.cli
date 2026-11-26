import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.helpers.helper_error import HelperError
from jarvis.helpers.helper_process import HelperProcess

RESTARTS = 3
RESTART_WINDOW_S = 60.0


def _ignore(*_args: Any) -> None:
    return None


class Helper:
    """A helper process kept alive across runs: `python -m <module>` fed one spec.

    `start` runs the helper and returns once it reports ready; a `HelperError` reaches the
    caller. The helper ends on `close`, on the death of this process and on `os.execv`, through
    its stdin closing. An unplanned exit restarts the helper on the reader thread; the third
    unplanned exit within `RESTART_WINDOW_S` seconds, counting a restart that fails to report
    ready, leaves it stopped: one ERROR is logged and `on_failed(text)` is called. `on_ready` runs
    before the first `on_event` and `on_wake` of each run, and all three run on the reader thread
    except the first `on_ready`, which runs in `start`'s caller. `wake` set by `on_wake` gives
    the child a wake pipe. The helper's stderr is appended to `log_path`. `failed` reports a
    stopped helper. `send` hands a command to the helper's `wait_closed`. `close` returns with no
    child process and no reader thread left.
    """

    def __init__(
        self,
        name: str,
        module: str,
        spec: dict[str, Any],
        log_path: Path,
        on_ready: Callable[[dict[str, Any]], None],
        on_failed: Callable[[str], None],
        on_event: Callable[[dict[str, Any]], None] | None = None,
        on_wake: Callable[[], None] | None = None,
    ) -> None:
        self._name = name
        self._command = self.command(module)
        self._spec = spec
        self._log_path = log_path
        self._on_ready = on_ready
        self._on_failed = on_failed
        self._on_event = on_event or _ignore
        self._on_wake = on_wake or _ignore
        self._wake = on_wake is not None
        self._lock = threading.Lock()
        self._run: HelperProcess | None = None
        self._retired: HelperProcess | None = None
        self._exits: deque[float] = deque(maxlen=RESTARTS)
        self._closed = False
        self.failed = False

    @staticmethod
    def command(module: str) -> list[str]:
        """Returns the command line that runs `module` as a helper."""
        return [sys.executable, "-m", module]

    def start(self) -> None:
        """Starts the helper and returns once it reports ready."""
        with self._lock:
            self._run = self._launch()

    def send(self, command: dict[str, Any]) -> None:
        """Writes `command` as one JSON line to the running helper; a stopped helper drops it."""
        with self._lock:
            run = self._run
        if run is not None:
            run.send(command)

    def close(self) -> None:
        """Ends the helper; later calls return."""
        with self._lock:
            self._closed = True
            run, retired = self._run, self._retired
            self._run = self._retired = None
        for process in (run, retired):
            if process is not None:
                process.close()

    def _launch(self) -> HelperProcess:
        run = HelperProcess(
            self._name,
            self._command,
            self._spec,
            self._log_path,
            self._wake,
            self._on_ready,
            self._on_event,
            self._on_wake,
            self._exited,
        )
        run.start()
        logger.info("{} helper ready (pid {})", self._name, run.pid)
        return run

    def _exited(self, code: int) -> None:
        with self._lock:
            stopped = self._restart(f"exited with code {code}")
        if stopped is not None:
            logger.error(stopped)
            self._on_failed(stopped)

    def _restart(self, reason: str) -> str | None:
        while not self._closed:
            self._exits.append(time.monotonic())
            logger.error("{} helper {}", self._name, reason)
            span = self._exits[-1] - self._exits[0]
            if len(self._exits) == RESTARTS and span <= RESTART_WINDOW_S:
                self.failed = True
                return (
                    f"{self._name} helper stopped after {RESTARTS} exits within "
                    f"{RESTART_WINDOW_S:.0f} s ({reason})"
                )
            if self._retired is not None:
                self._retired.close()
            self._retired, self._run = self._run, None
            try:
                self._run = self._launch()
            except HelperError as error:
                reason = f"restart failed: {error}"
            else:
                return None
        return None
