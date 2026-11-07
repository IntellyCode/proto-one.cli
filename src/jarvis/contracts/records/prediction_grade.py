from typing import Literal

from pydantic import BaseModel


class PredictionGrade(BaseModel):
    """Claude's grade of one prediction against the page, with a quote as evidence."""

    prediction_id: str
    outcome: Literal["hit", "partial", "miss"]
    evidence_quote: str
