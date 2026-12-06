from pathlib import Path

import numpy as np
import pytest

from jarvis.audio.address_classifier import PREFIX, WEIGHTS, AddressClassifier, features
from jarvis.memory.embedder import EMBED_MODEL, Embedder

ROOT = Path(__file__).parents[2]


class FakeEmbedder:
    """Embeds a text as one unit vector per keyword and records the texts."""

    def __init__(self):
        self.texts: list[str] = []

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Returns [1, 0] for a text holding 'hey', [0, 1] otherwise."""
        self.texts += texts
        return np.array([[1.0, 0.0] if "hey" in t else [0.0, 1.0] for t in texts])


def test_the_head_reads_the_embedding_and_the_punctuation_at_the_threshold(tmp_path: Path):
    path = tmp_path / "head.npz"
    coef = np.array([4.0, -4.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
    np.savez(path, coef=coef, intercept=np.float32(0.0))
    embedder = FakeEmbedder()
    classifier = AddressClassifier(embedder, path, threshold=0.5)  # type: ignore[arg-type]

    assert classifier.probability("hey [NAME]") > 0.98
    assert classifier.addressed("hey [NAME]")
    assert not classifier.addressed("[NAME] was slow")
    assert embedder.texts[0] == PREFIX + "hey [NAME]"


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("[NAME], what time is it?", [1, 0, 1, 0, 0, 1]),
        ("[NAME]?", [0, 1, 1, 0, 1, 1]),
        ("Thank you, [NAME].", [0, 1, 0, 1, 1, 0]),
        ("So, [NAME] was slow again, right?", [0, 0, 0, 1, 0, 0]),
        ("I told [NAME]", [0, 0, 0, 0, 1, 0]),
        ("Hey Max, have you seen what [NAME] is doing?", [0, 0, 0, 0, 0, 0]),
        ("no name here", [0, 0, 0, 0, 0, 0]),
    ],
)
def test_the_features_mark_the_punctuation_around_the_placeholder(text, found):
    assert features(text).tolist() == found


def test_the_shipped_weights_fit_the_gemma_embedding_and_the_features():
    weights = np.load(WEIGHTS)
    assert weights["coef"].shape == (768 + 6,)
    assert np.isfinite(weights["coef"]).all()
    assert np.isfinite(weights["intercept"])


@pytest.fixture(scope="module")
def shipped() -> AddressClassifier:
    return AddressClassifier(Embedder(EMBED_MODEL, ROOT / "models"), WEIGHTS, threshold=0.5)


@pytest.mark.models
@pytest.mark.parametrize(
    ("text", "addressed"),
    [
        ("[NAME], what time is it?", True),
        ("[NAME]?", True),
        ("[NAME].", True),
        ("[NAME],", True),
        ("Good morning, [NAME].", True),
        ("Thank you, [NAME].", True),
        ("Hey [NAME], can you please draft an email to my father, my mother and my sister "
         "saying that I arrive on Friday and would love to have dinner on Saturday?", True),
        ("Hey Max, have you seen what [NAME] is doing?", False),
        ("So, [NAME] was slow again, right?", False),
        ("I was working with [NAME] until late at night, and the thing is that when [NAME] "
         "speaks the echo canceller still lets some of the voice through.", False),
        ("We talk again tomorrow with [NAME].", False),
    ],
)  # fmt: skip
def test_the_shipped_classifier_reads_canonical_sentences(shipped, text, addressed):
    assert shipped.addressed(text) is addressed
