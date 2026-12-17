from pathlib import Path

import numpy as np
from scipy.special import erf

WEIGHTS = Path(__file__).with_name("reflex_head.npz")
GATE_WEIGHTS = Path(__file__).with_name("reflex_gate.npz")


class ReflexHead:
    """A softmax over a feature vector, from the weights stored at `path`.

    The file holds `labels`, an optional hidden layer (`w1` with one row per hidden unit and `b1`,
    followed by the exact GELU) and the output layer: `coef` with one row per label and
    `intercept` with one value per label. A file without `w1` is a linear softmax.
    tools/train_reflex.py writes the file. `probabilities()` returns the softmax of a vector over
    the labels, in label order.
    """

    def __init__(self, path: Path) -> None:
        weights = np.load(path)
        self.labels: list[str] = [str(label) for label in weights["labels"]]
        self._coef = weights["coef"].astype(np.float32)
        self._intercept = weights["intercept"].astype(np.float32)
        self._hidden = "w1" in weights.files
        if self._hidden:
            self._w1 = weights["w1"].astype(np.float32)
            self._b1 = weights["b1"].astype(np.float32)

    def probabilities(self, vector: np.ndarray) -> np.ndarray:
        """Returns the probability of each label for `vector`, in label order."""
        vector = vector.astype(np.float32)
        if self._hidden:
            pre = self._w1 @ vector + self._b1
            vector = 0.5 * pre * (1.0 + erf(pre / np.sqrt(np.float32(2.0))))
        logits = self._coef @ vector + self._intercept
        probabilities = np.exp(logits - logits.max())
        return probabilities / probabilities.sum()
