import numpy as np
import pytest

from jarvis.reflex.reflex_head import ReflexHead
from tools import train_reflex

CLASSES = ["greeting", "silence_unfinished"]


def clusters(count: int = 40) -> tuple[np.ndarray, list[str], list[str]]:
    """Two classes of 4-dimensional vectors around opposite means, with their texts."""
    rng = np.random.default_rng(5)
    greeting = rng.normal(size=(count, 4)) + np.array([3.0, 0.0, 0.0, 0.0])
    unfinished = rng.normal(size=(count, 4)) - np.array([3.0, 0.0, 0.0, 0.0])
    vectors = np.vstack([greeting, unfinished]).astype(np.float32)
    labels = ["greeting"] * count + ["silence_unfinished"] * count
    texts = ["word " * (number % 7 + 1) for number in range(2 * count)]
    return vectors, labels, texts


@pytest.mark.parametrize(("hidden", "words"), [(0, False), (0, True), (8, False), (8, True)])
def test_an_exported_head_loads_and_agrees_with_the_trained_network(tmp_path, hidden, words):
    vectors, labels, texts = clusters()
    features = train_reflex.features_of(vectors, texts, words)
    model = train_reflex.train(features, labels, CLASSES, hidden)
    path = tmp_path / "head.npz"
    train_reflex.export(model, hidden, CLASSES, words, path)
    head = ReflexHead(path)
    probs = train_reflex.probabilities(model, features)
    assert head.labels == CLASSES
    for row in range(0, len(labels), 9):
        label, probability = head.predict(vectors[row], words=len(texts[row].split()))
        assert label == CLASSES[int(probs[row].argmax())]
        assert probability == pytest.approx(float(probs[row].max()), abs=1e-4)
    accuracy = np.mean(
        [
            head.predict(vector, len(text.split()))[0] == label
            for vector, text, label in zip(vectors, texts, labels, strict=True)
        ]
    )
    assert accuracy > 0.95


def test_a_threshold_is_the_lowest_that_keeps_false_sounds_under_the_limit():
    probs = np.array([[0.6, 0.4], [0.2, 0.8], [0.1, 0.9]])
    silent = np.array([True, True, True])
    speaking = {"greeting"}
    classes = ["greeting", "silence_unfinished"]
    threshold = train_reflex.pick_threshold(probs, classes, speaking, silent)
    assert threshold == pytest.approx(0.61)
    assert train_reflex.fires(probs[:1], classes, speaking, 0.5).all()
    assert not train_reflex.fires(probs[:1], classes, speaking, 0.61).any()


def test_a_silent_top_class_never_fires():
    probs = np.array([[0.1, 0.9]])
    assert not train_reflex.fires(probs, CLASSES, {"greeting"}, 0.5).any()
