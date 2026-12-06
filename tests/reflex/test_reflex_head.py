import numpy as np
import pytest

from jarvis.reflex.reflex_head import WEIGHTS, ReflexHead


def head(tmp_path) -> ReflexHead:
    path = tmp_path / "head.npz"
    coef = np.array([[4.0, 0.0], [0.0, 4.0], [0.0, 0.0]], dtype=np.float32)
    np.savez(path, coef=coef, intercept=np.zeros(3, np.float32), labels=np.array(["a", "b", "c"]))
    return ReflexHead(path)


def test_predict_returns_the_most_probable_label_and_its_probability(tmp_path):
    label, probability = head(tmp_path).predict(np.array([1.0, 0.0], dtype=np.float32))
    expected = np.exp(4.0) / (np.exp(4.0) + 2.0)
    assert label == "a"
    assert probability == pytest.approx(expected, abs=1e-6)


def test_the_probabilities_of_a_flat_vector_are_equal(tmp_path):
    _, probability = head(tmp_path).predict(np.zeros(2, dtype=np.float32))
    assert abs(probability - 1 / 3) < 1e-6


def test_the_shipped_weights_hold_nine_classes_over_768_dimensions():
    shipped = ReflexHead(WEIGHTS)
    assert sorted(shipped.labels) == sorted(
        [
            "greeting",
            "presence",
            "task_ack",
            "understood",
            "thinking",
            "thanks_received",
            "goodbye",
            "good_night",
            "silence",
        ]
    )
    label, probability = shipped.predict(np.zeros(768, dtype=np.float32))
    assert label in shipped.labels
    assert 0.0 < probability <= 1.0
