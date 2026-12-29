import asyncio
import faulthandler
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from loguru import logger

STALL_HEADER = "=== Event loop stalled at"
STALL_S = 5.0
"""The length of an event-loop stall that is written to `stalls.log`, in seconds."""


class LoopWatch:
    """Reports a stalled event loop from its own watch thread.

    `run` stores the clock in `_beat` every quarter of the stall length. The `loop-watch` daemon
    thread wakes on the same interval and, when the beat stands still for longer than `stall_s`,
    appends a header with the wall-clock time and the stall length to `dump_path`, dumps every
    thread's stack through `faulthandler` and logs the stall at ERROR. The first beat after a
    stall logs the resume at INFO and arms the watch for the next stall; each stall appends one
    dump. `start` clears the stop event and sets the beat to the current time, so a stopped
    watch starts again; the thread stops when `run` ends. Time comes from `now`, which defaults
    to `time.monotonic`.
    """

    def __init__(
        self,
        stall_s: float,
        dump_path: Path,
        now: Callable[[], float] = time.monotonic,
    ):
        self._stall_s = stall_s
        self._dump_path = dump_path
        self._now = now
        self._beat = now()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._dumped = False
        self._stalled_s = 0.0

    async def run(self):
        """Stores the clock in the beat every quarter of the stall length.

        The watch thread stops when this task ends.
        """
        try:
            while True:
                self._beat = self._now()
                await asyncio.sleep(self._stall_s / 4)
        finally:
            self.stop()

    def start(self):
        """Clears the stop event, sets the beat to now and starts the watching daemon thread."""
        self._stop.clear()
        self._beat = self._now()
        self._dumped = False
        self._thread = threading.Thread(target=self._watch, name="loop-watch", daemon=True)
        self._thread.start()

    def stop(self):
        """Sets the stop event and waits for the watch thread to end."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()

    def _watch(self):
        while not self._stop.wait(self._stall_s / 4):
            stalled_s = self._now() - self._beat
            if stalled_s > self._stall_s:
                if not self._dumped:
                    self._stalled_s = stalled_s
                    self._dump(stalled_s)
                    self._dumped = True
            elif self._dumped:
                self._dumped = False
                logger.warning("Event loop resumed after {:.1f} s", self._stalled_s)

    def _dump(self, stalled_s: float):
        self._dump_path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().isoformat(sep=" ", timespec="seconds")
        with self._dump_path.open("a", encoding="utf-8") as handle:
            handle.write(f"{STALL_HEADER} {stamp} for {stalled_s:.1f} s\n")
            faulthandler.dump_traceback(file=handle, all_threads=True)
        logger.error("Event loop stalled for {:.1f} s; stacks in {}", stalled_s, self._dump_path)
