from collections.abc import Callable, Iterable

from jarvis.contracts import AgentRecord


class AgentCores:
    """The numbered cores Jarvis's agents hold, one per agent, `limit` in all.

    A live agent keeps its core; a finished one keeps it for `keep_s` seconds and then is recent.

    Args:
        records: Returns the records of every agent.
        limit: The number of cores.
        keep_s: The seconds a finished agent keeps its core.
        clock: Returns the time in seconds since the epoch.
        changed: Takes each record whose core `take` or `expire` removes.
    """

    def __init__(
        self,
        records: Callable[[], Iterable[AgentRecord]],
        limit: int,
        keep_s: float,
        clock: Callable[[], float],
        changed: Callable[[AgentRecord], None],
    ):
        self._records = records
        self._limit = limit
        self._keep_s = keep_s
        self._clock = clock
        self._changed = changed

    def take(self, record: AgentRecord):
        """Leaves `record` holding a core: the one it has, else the lowest free one.

        With every core held, the finished agent idle longest moves to recent and `record` takes
        its core.

        Raises:
            ValueError: Running agents hold every core.
        """
        self.expire()
        if record.core is not None:
            return
        held = {other.core for other in self._records() if other.core is not None}
        free = next((n for n in range(1, self._limit + 1) if n not in held), None)
        if free is None:
            finished = [other for other in self._records() if other.core and not other.live]
            if not finished:
                raise ValueError(f"{self._limit} of {self._limit} agents run; wait or stop one")
            oldest = min(finished, key=lambda other: other.ended_ts or 0.0)
            free, oldest.core = oldest.core, None
            self._changed(oldest)
        record.core = free

    def expire(self):
        """Moves every agent finished `keep_s` seconds ago to recent, freeing its core."""
        now = self._clock()
        for record in list(self._records()):
            if (
                record.core is not None
                and not record.live
                and record.ended_ts is not None
                and now - record.ended_ts >= self._keep_s
            ):
                record.core = None
                self._changed(record)
