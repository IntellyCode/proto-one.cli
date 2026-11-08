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
DEFAULT_SOURCE = "conversation"


def source_factor(
    source: str | None, source_weights: dict[str, float], *, deep: bool = False
) -> float:
    """Returns the recall factor of `source`, 1.0 in a deep recall.

    A memory with no source counts as `DEFAULT_SOURCE`. A source absent from `source_weights`
    takes the factor of `DEFAULT_SOURCE`.
    """
    if deep:
        return 1.0
    return source_weights.get(source or DEFAULT_SOURCE, source_weights.get(DEFAULT_SOURCE, 1.0))


def kind_weight(
    kind: str, source: str | None, source_weights: dict[str, float], *, deep: bool = False
) -> float:
    """Returns `KIND_WEIGHTS[kind]` times the source factor of `source`."""
    return KIND_WEIGHTS[kind] * source_factor(source, source_weights, deep=deep)


def retention(age_h: float, strength: float, base_h: float) -> float:
    """Returns `exp(-age_h / (base_h * strength))`, the MemoryBank forgetting curve."""
    return math.exp(-age_h / (base_h * strength))


def rrf(ranks: list[int], k: int = 60) -> float:
    """Returns the reciprocal rank fusion score `sum(1 / (k + rank))` of 1-based ranks."""
    return sum(1 / (k + rank) for rank in ranks)


def score(relevance: float, retention: float, importance: float, kind_weight: float) -> float:
    """Returns `relevance * (0.15 + 0.85 * retention) * (0.5 + 0.5 * importance) * kind_weight`."""
    return relevance * (0.15 + 0.85 * retention) * (0.5 + 0.5 * importance) * kind_weight
