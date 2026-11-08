from typing import Literal

from pydantic import BaseModel


class RecalledItem(BaseModel):
    """One memory or turn returned by recall; `ref` is the memory id or the turn id.

    `cosine` is the similarity of the item to the recall query that the search produced, and
    `score` its final ranking score.
    """

    ref: str
    source: Literal["memory", "turn"]
    kind: str
    text: str
    created_ts: float
    confidence: float
    score: float
    cosine: float = 0.0
