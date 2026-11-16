import numpy as np
import pytest

from jarvis.people.owner_voice import OwnerVoice


class FakeEmbedder:
    """`SpeakerEmbedder` that returns a fixed unit vector."""

    def embed(self, samples: np.ndarray) -> np.ndarray:
        """Returns the first unit vector of three dimensions."""
        return np.array([1.0, 0.0, 0.0], dtype=np.float32)


class FakeGallery:
    """`VoiceGallery` holding the owner's score, or no owner profile at None."""

    def __init__(self, score: float | None):
        self._score = score

    def knows(self, person_id: str) -> bool:
        """Returns whether the owner has a profile."""
        return self._score is not None

    def scores(self, vector: np.ndarray) -> dict[str, float]:
        """Returns the owner's score."""
        return {"owner": self._score}

    def high(self, person_id: str) -> float:
        """Returns the known floor 0.45."""
        return 0.45


@pytest.mark.parametrize(
    ("score", "match"), [(0.6, (0.6, True)), (0.3, (0.3, False)), (None, None)]
)
def test_the_owner_match_scores_at_the_owners_known_floor(score, match):
    voice = OwnerVoice(FakeEmbedder(), FakeGallery(score))
    assert voice.match(np.zeros(8000, dtype=np.float32)) == match
