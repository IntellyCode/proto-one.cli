from pydantic import BaseModel, PositiveFloat

from jarvis.contracts.literals import Effort


class WorkersConfig(BaseModel):
    """Worker concurrency, per-effort limits, web access and the escalation session cap.

    `max_budget_usd` caps one worker session per effort in USD; `escalation_budget_usd` caps one
    escalation session.
    """

    max_concurrent: int
    max_turns: dict[Effort, int]
    max_budget_usd: dict[Effort, PositiveFloat]
    tool_cap: dict[Effort, int]
    allow_web: bool
    escalation_budget_usd: PositiveFloat
