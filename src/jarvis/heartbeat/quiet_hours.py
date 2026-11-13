from datetime import datetime, time, timedelta


class QuietHours:
    """A daily local-time window from `start` inclusive to `end` exclusive.

    `start` and `end` are `HH:MM` strings. The window spans midnight when `start` is later than
    `end`, and equal times give an empty window.
    """

    def __init__(self, start: str, end: str) -> None:
        self._start = time.fromisoformat(start)
        self._end = time.fromisoformat(end)

    def contains(self, local: datetime) -> bool:
        """Returns whether the wall-clock time of `local` lies inside the window."""
        now = local.time()
        if self._start <= self._end:
            return self._start <= now < self._end
        return now >= self._start or now < self._end

    def seconds_to_end(self, local: datetime) -> float:
        """Returns the seconds from `local` to the next end of the window."""
        end = datetime.combine(local.date(), self._end, local.tzinfo)
        if end <= local:
            end += timedelta(days=1)
        return (end - local).total_seconds()
