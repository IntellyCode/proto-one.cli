"""A wall clock a scenario sets; it runs on from where it was set."""

import datetime
import time


class SetClock:
    """The real time until `set`, and from then on the set time of day."""

    def __init__(self):
        self._ahead = 0.0

    def now(self) -> float:
        """Epoch seconds."""
        return time.time() + self._ahead

    def set(self, hour: int, minute: int = 0):
        """Sets the clock to `hour:minute` of today."""
        day = datetime.date.today()
        moment = datetime.datetime.combine(day, datetime.time(hour, minute))
        self._ahead = moment.timestamp() - time.time()
