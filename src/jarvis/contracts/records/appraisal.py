from typing import Any, Literal

from pydantic import BaseModel

from jarvis.contracts.literals import Effort, Feeling

SALIENCE_FACTOR = {1: 0.5, 2: 1.0, 3: 1.5}


class Appraisal(BaseModel):
    """One appraised experience, as stored in the `appraisals` table.

    `salience` is 1..3 and `elegance` -2..2. Each `bearing` item is
    `{family, trait_id, direction, sign}`. `weight` is set by code from the source weight and the
    salience.
    """

    appraisal_id: str
    ts: float
    source_kind: Literal[
        "conversation", "heartbeat_read", "worker_result", "prediction_check", "taste_duel"
    ]
    source_ref: str
    conversation_id: str | None
    episode: str
    quote: str | None
    novelty: Literal["expected", "new", "surprising"]
    prediction_id: str | None
    prediction_outcome: Literal["hit", "partial", "miss"] | None
    concern_ids: list[str]
    conduciveness: Literal["helps", "hinders", "mixed", "neutral"]
    agency: Literal["self", "denis", "author", "world"]
    coping: Literal["handled", "within_reach", "beyond_me"]
    norm_fit: Literal["fits", "strains"]
    norm_commit_id: str | None
    feeling: Feeling
    salience: int
    elegance: int | None
    elegance_reason: str | None
    bearing: list[dict[str, Any]] = []
    reason: str
    signal_ids: list[str] = []
    weight: float
    model: str
    effort: Effort
    run_id: str
    status: Literal["active", "expired", "reverted"] = "active"
