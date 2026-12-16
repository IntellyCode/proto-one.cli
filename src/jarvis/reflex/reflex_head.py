from pathlib import Path

import numpy as np

WEIGHTS = Path(__file__).with_name("reflex_head.npz")
LAYER_NORM_EPS = 1e-5


class ReflexHead:
    """A softmax over a text embedding, from the weights stored at `path`.

    The file holds `labels`, `coef` and `intercept` (the softmax layer). Optionally it holds
    `words_input` (1 when the head reads `log(1 + words)` after the vector), and a hidden layer:
    `hidden_weight` and `hidden_bias`, then `norm_gain` and `norm_bias` for a layer norm, whose
    output runs through a ReLU before the softmax layer. A file without these keys is a linear
    head over the vector. tools/train_reflex.py writes the file. `predict()` returns the most
    probable label of a vector and its probability.
    """

    def __init__(self, path: Path) -> None:
        weights = np.load(path)
        names = set(weights.files)
        self.labels: list[str] = [str(label) for label in weights["labels"]]
        self._coef = weights["coef"].astype(np.float32)
        self._intercept = weights["intercept"].astype(np.float32)
        self._words_input = "words_input" in names and bool(weights["words_input"])
        self._hidden = (
            (
                weights["hidden_weight"].astype(np.float32),
                weights["hidden_bias"].astype(np.float32),
                weights["norm_gain"].astype(np.float32),
                weights["norm_bias"].astype(np.float32),
            )
            if "hidden_weight" in names
            else None
        )

    def predict(self, vector: np.ndarray, words: int) -> tuple[str, float]:
        """Returns the label of `vector` for an utterance of `words` words, and its probability."""
        features = vector.astype(np.float32)
        if self._words_input:
            features = np.append(features, np.float32(np.log1p(words)))
        if self._hidden is not None:
            features = self._hidden_layer(features)
        logits = self._coef @ features + self._intercept
        probabilities = np.exp(logits - logits.max())
        probabilities /= probabilities.sum()
        best = int(probabilities.argmax())
        return self.labels[best], float(probabilities[best])

    def _hidden_layer(self, features: np.ndarray) -> np.ndarray:
        """Returns the hidden layer's output: a linear map, a layer norm, then a ReLU."""
        weight, bias, gain, shift = self._hidden
        hidden = weight @ features + bias
        normalised = (hidden - hidden.mean()) / np.sqrt(hidden.var() + LAYER_NORM_EPS)
        return np.maximum(normalised * gain + shift, 0.0)
