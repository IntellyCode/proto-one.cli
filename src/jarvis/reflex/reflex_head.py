from pathlib import Path

import numpy as np

WEIGHTS = Path(__file__).with_name("reflex_head.npz")


class ReflexHead:
    """A softmax layer over a text embedding, from the weights stored at `path`.

    The file holds `coef` (classes by embedding width), `intercept` and `labels`, written by
    tools/train_reflex.py; `WEIGHTS` ships in the repository. `predict()` returns the most
    probable label of a vector and its probability.
    """

    def __init__(self, path: Path) -> None:
        weights = np.load(path)
        self._coef = weights["coef"].astype(np.float32)
        self._intercept = weights["intercept"].astype(np.float32)
        self.labels: list[str] = [str(label) for label in weights["labels"]]

    def predict(self, vector: np.ndarray) -> tuple[str, float]:
        """Returns the label of `vector` with the highest probability and that probability."""
        logits = self._coef @ vector + self._intercept
        probabilities = np.exp(logits - logits.max())
        probabilities /= probabilities.sum()
        best = int(probabilities.argmax())
        return self.labels[best], float(probabilities[best])
