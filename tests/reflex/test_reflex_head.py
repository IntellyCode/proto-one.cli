import numpy as np
import pytest

from jarvis.reflex.reflex_features import DIMENSIONS
from jarvis.reflex.reflex_head import GATE_WEIGHTS, WEIGHTS, ReflexHead


def linear(tmp_path, coef, intercept, labels) -> ReflexHead:
    path = tmp_path / "head.npz"
    np.savez(
        path,
        coef=np.array(coef, dtype=np.float32),
        intercept=np.array(intercept, dtype=np.float32),
        labels=np.array(labels),
    )
    return ReflexHead(path)


def test_probabilities_are_the_softmax_of_the_linear_layer_in_label_order(tmp_path):
    head = linear(tmp_path, [[4.0, 0.0], [0.0, 4.0], [0.0, 0.0]], [0.0] * 3, ["a", "b", "c"])
    probabilities = head.probabilities(np.array([1.0, 0.0], dtype=np.float32))
    expected = np.array([np.exp(4.0), 1.0, 1.0]) / (np.exp(4.0) + 2.0)
    assert head.labels == ["a", "b", "c"]
    assert probabilities == pytest.approx(expected, abs=1e-6)


def test_a_flat_vector_gives_equal_probabilities(tmp_path):
    head = linear(tmp_path, [[4.0, 0.0], [0.0, 4.0], [0.0, 0.0]], [0.0] * 3, ["a", "b", "c"])
    assert head.probabilities(np.zeros(2, dtype=np.float32)) == pytest.approx([1 / 3] * 3)


def test_the_intercept_shifts_each_label(tmp_path):
    head = linear(tmp_path, [[0.0, 0.0], [0.0, 0.0]], [0.0, np.log(3.0)], ["a", "b"])
    assert head.probabilities(np.zeros(2, dtype=np.float32)) == pytest.approx([0.25, 0.75])


def test_the_shipped_weights_and_gate_load_over_the_feature_dimensions():
    head = ReflexHead(WEIGHTS)
    gate = ReflexHead(GATE_WEIGHTS)
    assert gate.labels == ["silence", "speak"]
    assert set(head.labels) >= {"greeting", "presence_check", "silence_unfinished"}
    for shipped in (head, gate):
        probabilities = shipped.probabilities(np.zeros(DIMENSIONS, dtype=np.float32))
        assert probabilities.sum() == pytest.approx(1.0)
