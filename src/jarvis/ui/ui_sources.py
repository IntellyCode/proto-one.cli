from collections.abc import Callable

from pydantic import BaseModel

from jarvis.contracts import HumanState, SystemStatus, TurnView, WorkerTaskRecord


class UiSources(BaseModel):
    """The values the terminal pulls from the running app, each read on demand.

    `turn` is the turn controller's view, `human` the latest human state or None, `running` the
    queued and running worker tasks, `clause` the clause being spoken or None between replies,
    `connection_trouble` whether the voice lost its connection on the latest turn, `playing`
    whether audio reaches the device and `systems` the latest status of every registered system,
    which seeds a terminal that attaches after startup began.
    """

    turn: Callable[[], TurnView]
    human: Callable[[], HumanState | None]
    running: Callable[[], list[WorkerTaskRecord]]
    clause: Callable[[], str | None]
    connection_trouble: Callable[[], bool]
    playing: Callable[[], bool]
    systems: Callable[[], dict[str, SystemStatus]]
