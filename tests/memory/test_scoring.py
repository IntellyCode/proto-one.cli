import pytest

from jarvis.memory.scoring import (
    excluded,
    kind_weight,
    next_stability,
    retrievability,
    rrf,
    score,
)
from tests.contracts.samples import MEMORY

WEIGHTS = {"owner": 1.0, "conversation": 1.0, "heartbeat": 0.7, "reflection": 0.7}


def test_retrievability_is_point_nine_after_one_stability():
    assert retrievability(5.0, 5.0) == pytest.approx(0.9, abs=1e-12)


def test_a_later_use_grows_stability_more():
    assert next_stability(14.0, 1.0, 36500) == pytest.approx(18.32, abs=0.1)
    assert next_stability(14.0, 10.0, 36500) == pytest.approx(47.63, abs=0.1)


def test_next_stability_matches_py_fsrs_good_recall():
    """FSRS-6 recall at S 10, D 2.1181, R 0.8.

    10 * (1 + e^1.8722 * 8.8819 * 10^-0.1666 * (e^0.1592 - 1)).
    """
    assert retrievability(33.1596, 10.0) == pytest.approx(0.8, abs=1e-5)
    assert next_stability(10.0, 33.1596, 36500) == pytest.approx(77.9146, abs=1e-3)


def test_rrf_sums_reciprocal_ranks():
    assert rrf([1]) == pytest.approx(1 / 61)
    assert rrf([1, 2]) == pytest.approx(1 / 61 + 1 / 62)
    assert rrf([3], k=10) == pytest.approx(1 / 13)


def test_score_formula():
    assert score(1.0, 1.0, 1.0, 1.0) == pytest.approx(1.0)
    assert score(0.5, 0.0, 0.0, 0.8) == pytest.approx(0.5 * 0.15 * 0.5 * 0.8)
    assert score(0.2, 0.5, 0.6, 1.2) == pytest.approx(0.2 * 0.575 * 0.8 * 1.2)


def test_kind_weight_multiplies_the_source_factor():
    assert kind_weight("fact", "owner", WEIGHTS) == 1.0
    assert kind_weight("fact", None, WEIGHTS) == 1.0
    assert kind_weight("reflection", "reflection", WEIGHTS) == pytest.approx(0.7)
    assert kind_weight("reflection", "reflection", WEIGHTS, deep=True) == 1.0


def test_excluded_catches_a_flagged_memory():
    flagged = MEMORY.model_copy(update={"attrs": {"flagged": {"instruction": "x"}}})
    assert excluded(flagged, set())


def test_excluded_catches_a_stance_citing_a_flagged_memory():
    stance = MEMORY.model_copy(update={"kind": "stance", "attrs": {"evidence_refs": ["M-2"]}})
    assert excluded(stance, {"M-2"})
    assert not excluded(stance, set())
