from pydantic import BaseModel

from jarvis.contracts import HumanState, TurnState


class GateContext(BaseModel):
    """The situation a speech proposal is judged in.

    `idle_for_s` is the time spent in `idle`, 0 in any other state. `human` is None without a
    camera. `delivered_refs` is the ledger of source refs already spoken.
    """

    state: TurnState
    idle_for_s: float
    human: HumanState | None
    now: float
    last_proactive_ts: float | None
    quiet_hours: bool
    delivered_refs: set[str]
