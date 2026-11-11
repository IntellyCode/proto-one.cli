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


SAMPLE_RATE = 16000
TONES = {DENIS: 200.0, VARGA: 600.0}


def tone(axis: int, seconds: float) -> np.ndarray:
    """Returns `seconds` of a sine at the pitch `ToneEmbedder` embeds as basis `axis`."""
    t = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (0.3 * np.sin(2 * np.pi * TONES[axis] * t)).astype(np.float32)


class ToneEmbedder:
    """`SpeakerEmbedderPort` whose embedding is the basis vector of the nearest tone pitch."""

    def embed(self, samples: np.ndarray) -> np.ndarray:
        """Returns the basis vector whose tone lies nearest the dominant frequency."""
        peak = np.abs(np.fft.rfft(samples)).argmax() * SAMPLE_RATE / len(samples)
        axis = min(TONES, key=lambda a: abs(TONES[a] - peak))
        return voice(axis)
