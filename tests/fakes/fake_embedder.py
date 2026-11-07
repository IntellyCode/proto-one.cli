import hashlib
import re

import numpy as np

DIM = 768


class FakeEmbedder:
    """Deterministic 768-d unit vectors: the normalised sum of one random vector per distinct word.

    Texts sharing words share components, so overlapping texts have high cosine.
    """

    async def query(self, text: str) -> np.ndarray:
        """Returns the vector of `text`."""
        return _vector(text)

    async def documents(self, texts: list[str]) -> np.ndarray:
        """Returns the vectors of `texts`, one row each."""
        return np.stack([_vector(text) for text in texts])


def _vector(text: str) -> np.ndarray:
    total = np.zeros(DIM)
    for word in set(re.findall(r"\w+", text.lower())):
        seed = int.from_bytes(hashlib.sha256(word.encode()).digest()[:8])
        total += np.random.default_rng(seed).standard_normal(DIM)
    return (total / np.linalg.norm(total)).astype(np.float32)
