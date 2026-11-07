from typing import Literal

from pydantic import BaseModel


class Prediction(BaseModel):
    """One prediction of what a page says and its graded outcome, as stored in `predictions`."""

    prediction_id: str
    ts: float
    topic: str
    source_ref: str
    text: str
    outcome: Literal["hit", "partial", "miss"] | None
    evidence_quote: str | None
    graded_ts: float | None
    quote_verified: bool | None
