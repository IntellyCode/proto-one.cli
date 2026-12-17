import numpy as np

DIMENSIONS = 2305
EMBEDDING = 768


class ReflexFeatures:
    """Builds the vector the reflex heads read from the embeddings of one finished turn.

    The vector holds `EMBEDDING` values each of the mean of the owner's sentence vectors, the
    vector of his last sentence and the vector of the assistant's previous line (zeros when the
    conversation starts with the owner), then the flag `has_previous` (1.0 with a previous line,
    else 0.0): `DIMENSIONS` float32 values.
    """

    def vector(self, previous: np.ndarray | None, user: np.ndarray) -> np.ndarray:
        """Returns the feature vector of `user` (shape `(k, EMBEDDING)`, k >= 1) and `previous`."""
        out = np.zeros(DIMENSIONS, dtype=np.float32)
        out[:EMBEDDING] = user.mean(axis=0)
        out[EMBEDDING : 2 * EMBEDDING] = user[-1]
        if previous is not None:
            out[2 * EMBEDDING : 3 * EMBEDDING] = previous
            out[3 * EMBEDDING] = 1.0
        return out
