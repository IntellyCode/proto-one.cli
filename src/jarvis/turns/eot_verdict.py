from typing import Literal

from pydantic import BaseModel

from jarvis.contracts import EndOfTurnMode, HoldReason


class EotVerdict(BaseModel):
    """The end-of-turn decision of one pause tick.

    `p_end` is the fused end probability, unset until Smart Turn has scored the pause;
    `required_ms` is the silence the pause needs before a commit; `mode` is set on a commit and
    `hold_reason` on a hold.
    """

    action: Literal["wait", "commit", "hold"]
    mode: EndOfTurnMode | None
    p_end: float | None
    required_ms: float
    hold_reason: HoldReason | None
