from pathlib import Path

import numpy as np

from jarvis.audio.address_classifier import PREFIX, AddressClassifier


class FakeEmbedder:
    """Embeds a text as one unit vector per keyword and records the texts."""

    def __init__(self):
        self.texts: list[str] = []

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Returns [1, 0] for a text holding 'hey', [0, 1] otherwise."""
        self.texts += texts
        return np.array([[1.0, 0.0] if "hey" in t else [0.0, 1.0] for t in texts])


def test_the_head_turns_the_embedding_into_a_probability_at_the_threshold(tmp_path: Path):
    path = tmp_path / "head.npz"
    np.savez(path, coef=np.array([4.0, -4.0], dtype=np.float32), intercept=np.float32(0.0))
    embedder = FakeEmbedder()
    classifier = AddressClassifier(embedder, path, threshold=0.5)  # type: ignore[arg-type]

    assert classifier.probability("hey [NAME]") > 0.98
    assert classifier.addressed("hey [NAME]")
    assert not classifier.addressed("[NAME] was slow")
    assert embedder.texts[0] == PREFIX + "hey [NAME]"
