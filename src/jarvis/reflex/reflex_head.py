from pathlib import Path

import numpy as np

WEIGHTS = Path(__file__).with_name("reflex_head.npz")
GATE_WEIGHTS = Path(__file__).with_name("reflex_gate.npz")


class ReflexHead:
    """A softmax over a text embedding, from the weights stored at `path`.

    The file holds `labels` and a linear layer: `coef` with one row per label and `intercept` with
    one value per label. tools/train_reflex.py writes the file. `probabilities()` returns the
    softmax of a vector over the labels, in label order.
    """

    def __init__(self, path: Path) -> None:
        weights = np.load(path)
        self.labels: list[str] = [str(label) for label in weights["labels"]]
        self._coef = weights["coef"].astype(np.float32)
        self._intercept = weights["intercept"].astype(np.float32)

    def probabilities(self, vector: np.ndarray) -> np.ndarray:
        """Returns the probability of each label for `vector`, in label order."""
        logits = self._coef @ vector.astype(np.float32) + self._intercept
        probabilities = np.exp(logits - logits.max())
        return probabilities / probabilities.sum()
