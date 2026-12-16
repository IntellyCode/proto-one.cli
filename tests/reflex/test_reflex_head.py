import math

import numpy as np
import pytest

from jarvis.reflex.reflex_head import WEIGHTS, ReflexHead


def linear(tmp_path, coef, intercept, labels, words_input=None) -> ReflexHead:
    path = tmp_path / "head.npz"
    arrays = {
        "coef": np.array(coef, dtype=np.float32),
        "intercept": np.array(intercept, dtype=np.float32),
        "labels": np.array(labels),
    }
    if words_input is not None:
        arrays["words_input"] = np.array(words_input)
    np.savez(path, **arrays)
    return ReflexHead(path)


def test_predict_returns_the_most_probable_label_and_its_probability(tmp_path):
    head = linear(tmp_path, [[4.0, 0.0], [0.0, 4.0], [0.0, 0.0]], [0.0] * 3, ["a", "b", "c"])
    label, probability = head.predict(np.array([1.0, 0.0], dtype=np.float32), words=5)
    expected = np.exp(4.0) / (np.exp(4.0) + 2.0)
    assert label == "a"
    assert probability == pytest.approx(expected, abs=1e-6)


def test_the_probabilities_of_a_flat_vector_are_equal(tmp_path):
    head = linear(tmp_path, [[4.0, 0.0], [0.0, 4.0], [0.0, 0.0]], [0.0] * 3, ["a", "b", "c"])
    _, probability = head.predict(np.zeros(2, dtype=np.float32), words=1)
    assert abs(probability - 1 / 3) < 1e-6


def test_a_file_without_the_words_key_ignores_the_length(tmp_path):
    head = linear(tmp_path, [[4.0, 0.0], [0.0, 4.0]], [0.0, 0.0], ["a", "b"])
    vector = np.array([1.0, 0.0], dtype=np.float32)
    assert head.predict(vector, words=0) == head.predict(vector, words=500)


def test_the_length_input_is_the_log_of_one_plus_the_words(tmp_path):
    # Logits: a = log(1 + words), b = 0, c = -log(1 + words) on a zero vector.
    head = linear(
        tmp_path, [[0.0, 0.0, 1.0], [0.0, 0.0, 0.0], [0.0, 0.0, -1.0]], [0.0] * 3,
        ["a", "b", "c"], words_input=True,
    )  # fmt: skip
    label, probability = head.predict(np.zeros(2, dtype=np.float32), words=math.e - 1)
    expected = math.e / (math.e + 1 + 1 / math.e)
    assert label == "a"
    assert probability == pytest.approx(expected, abs=1e-6)


def test_a_hidden_layer_is_linear_then_layer_norm_then_relu(tmp_path):
    rng = np.random.default_rng(1)
    width, hidden, classes = 3, 4, 2
    weight = rng.normal(size=(hidden, width + 1)).astype(np.float32)
    bias = rng.normal(size=hidden).astype(np.float32)
    gain = rng.normal(size=hidden).astype(np.float32)
    shift = rng.normal(size=hidden).astype(np.float32)
    coef = rng.normal(size=(classes, hidden)).astype(np.float32)
    intercept = rng.normal(size=classes).astype(np.float32)
    path = tmp_path / "hidden.npz"
    np.savez(
        path, labels=np.array(["a", "b"]), words_input=np.array(True), coef=coef,
        intercept=intercept, hidden_weight=weight, hidden_bias=bias, norm_gain=gain,
        norm_bias=shift,
    )  # fmt: skip
    vector = rng.normal(size=width).astype(np.float32)
    words = 7
    features = np.append(vector, np.float32(np.log1p(words)))
    h = weight @ features + bias
    h = (h - h.mean()) / np.sqrt(h.var() + 1e-5) * gain + shift
    logits = coef @ np.maximum(h, 0.0) + intercept
    probs = np.exp(logits - logits.max())
    probs /= probs.sum()
    label, probability = ReflexHead(path).predict(vector, words=words)
    assert label == ["a", "b"][int(probs.argmax())]
    assert probability == pytest.approx(float(probs.max()), abs=1e-5)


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
    label, probability = shipped.predict(np.zeros(768, dtype=np.float32), words=3)
    assert label in shipped.labels
    assert 0.0 < probability <= 1.0
