from pydantic import BaseModel

from tools.stage_timings import StageTimings
from tools.state_transition import StateTransition


class TurnTrace(BaseModel):
    """One scripted turn: what was sent, what the app committed and how long each stage took.

    `social` marks a turn whose whole reply is the bridge line, so the mind stays silent.
    """

    index: int
    say: str
    commit_ts: float | None
    bridge_text: str | None
    bridge_source: str | None
    first_answer_text: str | None
    answer_end_ts: float | None
    social: bool
    timings: StageTimings
    state_transitions: list[StateTransition]
