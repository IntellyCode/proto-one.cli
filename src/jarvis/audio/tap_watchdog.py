"""One-shot timer that reports a tap which delivers no buffer."""

import threading
from collections.abc import Callable
from typing import Any


class TapWatchdog:
    """Reports a started tap that delivers no buffer within `timeout_s` seconds.

    `arm` starts a daemon timer. The first `beat` after an `arm` cancels the timer and resets the
    stall count to zero; `disarm` cancels it. A timer that expires increments the stall count and
    calls `on_stall(count)` on the timer thread; a later `arm` starts the next wait.
    """

    def __init__(
        self,
        timeout_s: float,
        on_stall: Callable[[int], None],
        timer_factory: Callable[..., Any] = threading.Timer,
    ):
        self._timeout_s = timeout_s
        self._on_stall = on_stall
        self._timer_factory = timer_factory
        self._timer: Any = None
        self._stalls = 0

    def arm(self):
        """Starts the wait for the first buffer."""
        self.disarm()
        self._timer = self._timer_factory(self._timeout_s, self._expired)
        self._timer.daemon = True
        self._timer.start()

    def beat(self):
        """Records a delivered buffer."""
        if self._timer is not None:
            self._stalls = 0
            self.disarm()

    def disarm(self):
        """Cancels the wait."""
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()

    def _expired(self):
        self._timer = None
        self._stalls += 1
        self._on_stall(self._stalls)
