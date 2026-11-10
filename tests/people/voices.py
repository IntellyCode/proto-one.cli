import numpy as np

DIM = 8
DENIS, VARGA, STRANGER, OTHER = 0, 1, 2, 3


def voice(axis: int, cosine: float = 1.0, towards: int = OTHER) -> np.ndarray:
    """Returns the unit vector at `cosine` to basis `axis`, leaning towards basis `towards`."""
    vector = np.zeros(DIM, dtype=np.float32)
    vector[axis] = cosine
    vector[towards] = np.sqrt(1.0 - cosine**2)
    return vector


def samples(vector: np.ndarray) -> np.ndarray:
    """Returns audio samples that `FakeSpeakerEmbedder` embeds as `vector`."""
    return np.asarray(vector, dtype=np.float32) * 3.0


class FakeSpeakerEmbedder:
    """`SpeakerEmbedderPort` whose embedding of a segment is its samples, unnormalised."""

    def embed(self, samples: np.ndarray) -> np.ndarray:
        """Returns `samples` as the embedding."""
        return samples
