import math

import pytest

from jarvis.memory.scoring import KIND_WEIGHTS, retention, rrf, score


def test_retention_follows_the_memorybank_curve():
    assert retention(0.0, 1.0, 24.0) == 1.0
    assert retention(24.0, 1.0, 24.0) == pytest.approx(math.exp(-1))
    assert retention(48.0, 2.0, 24.0) == pytest.approx(math.exp(-1))
    assert retention(720.0, 1.0, 24.0) == pytest.approx(math.exp(-30))


def test_rrf_sums_reciprocal_ranks():
    assert rrf([1]) == pytest.approx(1 / 61)
    assert rrf([1, 2]) == pytest.approx(1 / 61 + 1 / 62)
    assert rrf([3], k=10) == pytest.approx(1 / 13)


def test_score_formula():
    assert score(1.0, 1.0, 1.0, 1.0) == pytest.approx(1.0)
    assert score(0.5, 0.0, 0.0, 0.8) == pytest.approx(0.5 * 0.15 * 0.5 * 0.8)
    assert score(0.2, 0.5, 0.6, 1.2) == pytest.approx(0.2 * 0.575 * 0.8 * 1.2)


def test_kind_weights():
    assert {kind: KIND_WEIGHTS[kind] for kind in ("preference", "lesson", "stance")} == {
        "preference": 1.2,
        "lesson": 1.2,
        "stance": 1.2,
    }
    assert (KIND_WEIGHTS["fact"], KIND_WEIGHTS["reflection"]) == (1.0, 1.0)
    assert (KIND_WEIGHTS["episode"], KIND_WEIGHTS["turn"]) == (0.8, 0.8)
