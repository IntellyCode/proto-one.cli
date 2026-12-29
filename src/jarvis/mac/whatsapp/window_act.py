import threading

from jarvis.mac.whatsapp.act_stopped_error import ActStoppedError


class WindowAct:
    """One act on WhatsApp's window: run on a thread, stopped from outside it.

    The driver calls `step` ahead of each step and `leave` right ahead of the one that sends or
    calls. A stop ends the act at its next step while nothing has left; after `leave` the act
    runs to its end.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._stopped = False
        self._left = ""

    def stop(self) -> str:
        """Stops the act and returns what may have left already, "" when nothing will."""
        with self._lock:
            self._stopped = True
            return self._left

    def step(self):
        """Raises `ActStoppedError` when the act is stopped and nothing has left."""
        if self._stopped and not self._left:
            raise ActStoppedError("The WhatsApp act was stopped.")

    def leave(self, what: str):
        """Passes the point of no return, or raises `ActStoppedError` when the act is stopped.

        Args:
            what: What may have happened from here on, for example "the message may have gone out".
        """
        with self._lock:
            self.step()
            self._left = what
