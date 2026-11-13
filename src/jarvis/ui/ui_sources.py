from collections.abc import Callable

from pydantic import BaseModel

from jarvis.contracts import HumanState, SystemStatus, TurnView, WorkerStream, WorkerTaskRecord


class UiSources(BaseModel):
    """The values the terminal pulls from the running app, each read on demand.

    `turn` is the turn controller's view, `human` the latest human state or None, `running` the
    queued and running worker tasks, `clause` the clause being spoken or None between replies,
    `connection_trouble` whether the mind lost its connection on the latest turn, `playing`
    whether audio reaches the device, `systems` the latest status of every registered system,
    which seeds a terminal that attaches after startup began, `feed` the kept stream entries
    of a worker task, which the worker view shows when it opens, and `feed_size` the number of
    entries the feed keeps per task, which bounds the worker view's log.
    """

    turn: Callable[[], TurnView]
    human: Callable[[], HumanState | None]
    running: Callable[[], list[WorkerTaskRecord]]
    clause: Callable[[], str | None]
    connection_trouble: Callable[[], bool]
    playing: Callable[[], bool]
    systems: Callable[[], dict[str, SystemStatus]]
    feed: Callable[[str], list[WorkerStream]]
    feed_size: int
