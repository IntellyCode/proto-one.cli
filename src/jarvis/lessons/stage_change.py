from typing import Literal

from pydantic import BaseModel

from jarvis.contracts import Stage


class StageChange(BaseModel):
    """One rule moving to `stage` at `confidence`, with the observations that justify it."""

    rule_id: str
    op: Literal["promote", "demote", "retire"]
    stage: Stage
    confidence: float
    reason: str
    observation_ids: list[str]
