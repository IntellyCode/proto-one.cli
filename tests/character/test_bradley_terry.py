import pytest

from jarvis.character import bradley_terry


def test_transitive_outcomes_order_the_scores():
    scores = bradley_terry.fit([("a", "b"), ("b", "c"), ("a", "c"), ("a", "b")])
    assert scores["a"] > scores["b"] > scores["c"]
    assert sum(scores.values()) == pytest.approx(0.0, abs=1e-9)


def test_an_item_with_only_wins_has_a_finite_score():
    scores = bradley_terry.fit([("a", "b"), ("a", "c")])
    assert all(abs(score) < 10 for score in scores.values())
    assert bradley_terry.fit([]) == {}
