"""Trains the address classifier that wakes a muted Jarvis and judges typed lines.

The classifier reads a sentence whose assistant name is replaced by `PLACEHOLDER` and returns
the probability that the sentence speaks to the assistant. It is a logistic regression (C=64,
balanced classes) on the EmbeddingGemma vector (`CLASSIFICATION` prefix) of the sentence's
`window` joined with the six punctuation indicators of `features`, trained on the generated
sentences of tools/address_sentences.py and the owner's labelled sentences in
data/name_classifier/real.json (fields `text` with the name already replaced, `label`, `group`,
`source` `log` or `db`).

The script prints precision, recall and F1 of the addressed class for the punctuation rule,
the embedding head alone and the shipped head, on the owner's sentences under grouped five-fold
cross-validation repeated over three shuffles (a group of growing partials or identical
sentences stays in one fold; generated sentences train every fold), for the muted gate's logged
sentences (`log`) and for all labelled sentences. It then trains on everything and writes
`WEIGHTS` (src/jarvis/audio/address_classifier.npz).

Run: uv run python tools/train_address_classifier.py
"""

import json
import random
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_fscore_support

from jarvis.audio.address_classifier import PREFIX, SENTENCE_MARKS, WEIGHTS, features, window
from jarvis.memory.embedder import EMBED_MODEL, Embedder

sys.path.insert(0, str(Path(__file__).parent))
from address_sentences import generated  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "data" / "name_classifier" / "real.json"
FOLDS = 5
SHUFFLES = (3, 4, 5)
C = 64.0
THRESHOLD = 0.5


def punctuation_rule(text: str) -> int:
    """1 when a comma follows the name, or a sentence mark follows it after a comma or a mark."""
    found = features(text)
    return int(found[0] or (found[1] and (found[2] or found[3])))


def head() -> LogisticRegression:
    """The logistic head."""
    return LogisticRegression(max_iter=4000, C=C, class_weight="balanced")


def scores(truth: np.ndarray, guess: np.ndarray) -> str:
    """Precision, recall and F1 of the addressed class, formatted."""
    p, r, f, _ = precision_recall_fscore_support(truth, guess, average="binary", zero_division=0)
    return f"P={p:.2f} R={r:.2f} F1={f:.3f}"


def held_out(
    real_x: np.ndarray, real_y: np.ndarray, synth_x: np.ndarray, synth_y: np.ndarray,
    groups: list[str], seed: int,
) -> np.ndarray:  # fmt: skip
    """Held-out probabilities of the owner's sentences under one grouped fold shuffle."""
    unique = sorted(set(groups))
    random.Random(seed).shuffle(unique)
    fold = {group: index % FOLDS for index, group in enumerate(unique)}
    folds = np.array([fold[group] for group in groups])
    probability = np.zeros(len(real_y))
    for held in range(FOLDS):
        test = folds == held
        model = head().fit(
            np.vstack([synth_x, real_x[~test]]), np.concatenate([synth_y, real_y[~test]])
        )
        probability[test] = model.predict_proba(real_x[test])[:, 1]
    return probability


def report(name: str, truth: np.ndarray, guesses: list[np.ndarray], log: np.ndarray) -> None:
    """Prints the scores of the first shuffle and the mean F1 over the shuffles."""
    mean_log = np.mean(
        [
            precision_recall_fscore_support(truth[log], g[log], average="binary", zero_division=0)[
                2
            ]
            for g in guesses
        ]
    )
    mean_all = np.mean(
        [
            precision_recall_fscore_support(truth, g, average="binary", zero_division=0)[2]
            for g in guesses
        ]
    )
    print(f"{name:28s} log {scores(truth[log], guesses[0][log])} (mean F1 {mean_log:.3f}) | "
          f"all {scores(truth, guesses[0])} (mean F1 {mean_all:.3f})")  # fmt: skip


def main() -> None:
    real = json.loads(REAL.read_text())
    synth = generated(random.Random(7))
    real_text = [window(row["text"]) for row in real]
    real_y = np.array([row["label"] for row in real])
    groups = [row["group"] for row in real]
    log = np.array([row["source"] == "log" for row in real])
    synth_text = [window(text) for text, _ in synth]
    synth_y = np.array([label for _, label in synth])
    embedder = Embedder(EMBED_MODEL, ROOT / "models")
    vectors = embedder.embed_texts([PREFIX + text for text in real_text + synth_text])
    marks = np.stack([features(text) for text in real_text + synth_text])
    joined = np.hstack([vectors, marks])
    real_e, synth_e = vectors[: len(real)], vectors[len(real) :]
    real_x, synth_x = joined[: len(real)], joined[len(real) :]
    print(f"{len(real)} labelled sentences ({int(log.sum())} log, {int(real_y.sum())} addressed, "
          f"{len(set(groups))} groups), {len(synth)} generated ({int(synth_y.sum())} addressed); "
          f"sentence marks {SENTENCE_MARKS!r}")  # fmt: skip

    rule = np.array([punctuation_rule(text) for text in real_text])
    report("punctuation rule", real_y, [rule], log)
    embedding = [held_out(real_e, real_y, synth_e, synth_y, groups, seed) >= THRESHOLD
                 for seed in SHUFFLES]  # fmt: skip
    report("embedding head", real_y, embedding, log)
    shipped = [held_out(real_x, real_y, synth_x, synth_y, groups, seed) >= THRESHOLD
               for seed in SHUFFLES]  # fmt: skip
    report("embedding + punctuation head", real_y, shipped, log)

    model = head().fit(np.vstack([synth_x, real_x]), np.concatenate([synth_y, real_y]))
    np.savez(
        WEIGHTS, coef=model.coef_[0].astype(np.float32), intercept=np.float32(model.intercept_[0])
    )
    print(f"wrote {WEIGHTS}")


if __name__ == "__main__":
    main()
