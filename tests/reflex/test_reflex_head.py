import numpy as np
import pytest
import torch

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


def hidden_head(tmp_path, width=6, units=5, labels=3, seed=0):
    rng = np.random.default_rng(seed)
    weights = {
        "labels": np.array([f"l{i}" for i in range(labels)]),
        "w1": rng.normal(size=(units, width)).astype(np.float32),
        "b1": rng.normal(size=units).astype(np.float32),
        "coef": rng.normal(size=(labels, units)).astype(np.float32),
        "intercept": rng.normal(size=labels).astype(np.float32),
    }
    path = tmp_path / "hidden.npz"
    np.savez(path, **weights)
    return ReflexHead(path), weights


def test_a_file_with_a_hidden_layer_matches_a_torch_forward_of_the_same_weights(tmp_path):
    head, w = hidden_head(tmp_path)
    for seed in range(5):
        vector = np.random.default_rng(seed).normal(size=6).astype(np.float32)
        x = torch.from_numpy(vector)
        pre = x @ torch.from_numpy(w["w1"]).T + torch.from_numpy(w["b1"])
        hidden = torch.nn.functional.gelu(pre)
        logits = hidden @ torch.from_numpy(w["coef"]).T + torch.from_numpy(w["intercept"])
        expected = torch.softmax(logits, 0).numpy()
        assert head.probabilities(vector) == pytest.approx(expected, abs=1e-5)


def test_a_file_without_a_hidden_layer_matches_a_torch_linear_softmax(tmp_path):
    rng = np.random.default_rng(1)
    coef = rng.normal(size=(3, 6)).astype(np.float32)
    intercept = rng.normal(size=3).astype(np.float32)
    head = linear(tmp_path, coef, intercept, ["a", "b", "c"])
    vector = rng.normal(size=6).astype(np.float32)
    logits = torch.from_numpy(vector) @ torch.from_numpy(coef).T + torch.from_numpy(intercept)
    assert head.probabilities(vector) == pytest.approx(torch.softmax(logits, 0).numpy(), abs=1e-5)
