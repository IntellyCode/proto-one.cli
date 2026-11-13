"""Pure retrieval scoring.

FSRS retrievability and stability, reciprocal rank fusion and the final score.
"""

import math

from jarvis.contracts import Memory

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

# FSRS-6 defaults, research/repos/py-fsrs/fsrs/scheduler.py:31-53 (DEFAULT_PARAMETERS)
DECAY = -0.1542
FACTOR = 0.9 ** (1 / DECAY) - 1
W8, W9, W10 = 1.8722, 0.1666, 0.796
GOOD_DIFFICULTY = 6.4133 - math.exp(0.8334 * 2) + 1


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


def excluded(memory: Memory, flagged: set[str]) -> bool:
    """Returns whether `memory` is flagged or is a stance citing a flagged memory."""
    return bool(memory.attrs.get("flagged")) or (
        memory.kind == "stance"
        and bool(set(memory.attrs.get("evidence_refs", [])) & flagged)
    )


def retrievability(elapsed_days: float, stability: float) -> float:
    """Returns `(1 + FACTOR * elapsed_days / stability) ** DECAY`.

    The value is 0.9 at `elapsed_days == stability`; a negative `elapsed_days` counts as 0.
    """
    return (1 + FACTOR * max(elapsed_days, 0.0) / stability) ** DECAY


def next_stability(stability: float, elapsed_days: float, guard_days: float) -> float:
    """Returns the stability after a use `elapsed_days` after the previous one.

    The FSRS recall step at difficulty `GOOD_DIFFICULTY`:
    `S * (1 + e^W8 * (11 - D) * S^-W9 * (e^((1 - R) * W10) - 1))` with `R` the retrievability at
    the use; a use at once leaves `S` as it is, a use after a long gap multiplies it most. The
    result stays at most `guard_days`.
    """
    elapsed = max(elapsed_days, 0.0)
    current = (1 + FACTOR * elapsed / stability) ** DECAY
    growth = (
        math.exp(W8)
        * (11 - GOOD_DIFFICULTY)
        * stability**-W9
        * (math.exp((1 - current) * W10) - 1)
    )
    return min(stability * (1 + growth), guard_days)


def rrf(ranks: list[int], k: int = 60) -> float:
    """Returns the reciprocal rank fusion score `sum(1 / (k + rank))` of 1-based ranks."""
    return sum(1 / (k + rank) for rank in ranks)


def score(relevance: float, retrievability: float, importance: float, kind_weight: float) -> float:
    """Returns the score after FSRS retrievability.

    `relevance * (0.15 + 0.85 * retrievability) * (0.5 + 0.5 * importance) * kind_weight`.
    """
    return relevance * (0.15 + 0.85 * retrievability) * (0.5 + 0.5 * importance) * kind_weight
