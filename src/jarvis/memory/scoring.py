"""Pure retrieval scoring: retention decay, reciprocal rank fusion and the final score."""

import math

KIND_WEIGHTS: dict[str, float] = {
    "preference": 1.2,
    "lesson": 1.2,
    "stance": 1.2,
    "note": 1.2,
    "fact": 1.0,
    "gist": 1.0,
    "reflection": 1.0,
    "procedure": 1.0,
    "anticipation": 1.0,
    "sleep_log": 1.0,
    "episode": 0.8,
    "turn": 0.8,
}

TURN_IMPORTANCE = 0.5


def retention(age_h: float, strength: float, base_h: float) -> float:
    """Returns `exp(-age_h / (base_h * strength))`, the MemoryBank forgetting curve."""
    return math.exp(-age_h / (base_h * strength))


def rrf(ranks: list[int], k: int = 60) -> float:
    """Returns the reciprocal rank fusion score `sum(1 / (k + rank))` of 1-based ranks."""
    return sum(1 / (k + rank) for rank in ranks)


def score(relevance: float, retention: float, importance: float, kind_weight: float) -> float:
    """Returns `relevance * (0.15 + 0.85 * retention) * (0.5 + 0.5 * importance) * kind_weight`."""
    return relevance * (0.15 + 0.85 * retention) * (0.5 + 0.5 * importance) * kind_weight
