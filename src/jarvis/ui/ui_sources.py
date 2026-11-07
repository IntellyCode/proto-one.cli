from collections.abc import Callable

from pydantic import BaseModel

from jarvis.contracts import HumanState, TurnView, WorkerTaskRecord


class UiSources(BaseModel):
    """The values the terminal pulls from the running app, each read on demand.

    `turn` is the turn controller's view, `human` the latest human state or None, `running` the
    queued and running worker tasks, `spent_today` the USD spent on Claude since local midnight
    and `clause` the clause being spoken or None between replies.
    """

    turn: Callable[[], TurnView]
    human: Callable[[], HumanState | None]
    running: Callable[[], list[WorkerTaskRecord]]
    spent_today: Callable[[], float]
    clause: Callable[[], str | None]
