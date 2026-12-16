"""Trains the reflex's two linear heads over the EmbeddingGemma vector of an utterance's window.

The gate is a binary head, silence against speak. The class head is a softmax over every class of
config/presets/jarvis.reflex.yaml. Both read the window of the utterance with the `CLASSIFICATION`
prefix: its first 175 and last 175 words, or the whole text at 350 words or fewer.

Inputs under `<data>/reflex/`:

- `synthetic.jsonl`: rows `{"text": ..., "label": <class>}`; every class of the preset needs rows.
- `real.jsonl`: rows `{"text": ..., "label": <class>, "conversation_id": ...}` of the owner's
  turns and drafts. The label `vocative` is read as `presence_check`.
- `emb.npz`: the cached embeddings of the windows (`texts` and `vec`). Windows missing from it are
  embedded and written back to it.

The gate threshold is the lowest value at which the gate fires on at most 5% of the real silence
rows out of fold. Each fold trains a head on the synthetic rows and four fifths of the real rows,
grouped by conversation, and scores the held-out fifth, so no conversation trains the head that
scores it. The shipped weights, `reflex_gate.npz` and `reflex_head.npz`, train on the
synthetic rows and every real row.

Run: uv run python tools/train_reflex.py [--data <data folder>] [--out-dir <folder>]
"""

import argparse
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from jarvis.memory.embedder import CLASSIFICATION, EMBED_MODEL, Embedder
from jarvis.personality.preset import reflex_path
from jarvis.reflex.embed_window import EmbedWindow
from jarvis.reflex.reflex import GATE_LABELS
from jarvis.reflex.reflex_phrases import ReflexPhrases

ROOT = Path(__file__).resolve().parents[1]
PRESET = reflex_path(ROOT / "config", "jarvis")
WINDOW = EmbedWindow(350, "head_tail")
MERGED = {"vocative": "presence_check"}
REGULARISATION = 4.0
FALSE_OPENER_LIMIT = 0.05
FOLDS = 5
THRESHOLDS = np.round(np.arange(0.005, 1.0, 0.005), 3)
BATCH = 32
REPORT_STEP = 0.02


@dataclass
class Trained:
    """The result of a run: the gate threshold, its table and the two weight files.

    `false_openers` and `coverage` are the rates at the chosen threshold on the real rows out of
    fold; `table` holds the same rates for each threshold of `REPORT_STEP`.
    """

    gate_threshold: float
    false_openers: float
    coverage: float
    table: list[tuple[float, float, float]]
    gate: Path
    head: Path


def read_rows(path: Path) -> list[dict]:
    """Returns the JSON rows of `path`, with the merged labels."""
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for row in rows:
        row["label"] = MERGED.get(row["label"], row["label"])
    return rows


def embed_windows(
    texts: list[str], cache: Path, embed: Callable[[list[str]], np.ndarray]
) -> np.ndarray:
    """Returns the embeddings of the windows of `texts`, embedding the windows the cache lacks."""
    windows = [WINDOW.cut(text) for text in texts]
    known: dict[str, np.ndarray] = {}
    if cache.exists():
        loaded = np.load(cache, allow_pickle=True)
        known = dict(zip(loaded["texts"].tolist(), loaded["vec"], strict=True))
    missing = list(dict.fromkeys(window for window in windows if window not in known))
    if missing:
        prefixed = [CLASSIFICATION + window for window in missing]
        for start in range(0, len(prefixed), BATCH):
            vectors = embed(prefixed[start : start + BATCH])
            known.update(zip(missing[start : start + BATCH], vectors, strict=True))
        np.savez(
            cache,
            texts=np.array(list(known), dtype=object),
            vec=np.stack(list(known.values())),
        )
    return np.stack([known[window] for window in windows])


def fit(features: np.ndarray, targets: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Fits the class-balanced logistic regression and returns its coefficients and intercepts.

    Each row of the coefficients is one class of `targets` in value order, so the classes of the
    targets must be 0 to n-1. A binary fit becomes two rows, the first one zero.
    """
    model = LogisticRegression(C=REGULARISATION, class_weight="balanced", max_iter=3000)
    model.fit(features, targets)
    if len(model.classes_) == 2:
        return (
            np.vstack([np.zeros_like(model.coef_[0]), model.coef_[0]]),
            np.array([0.0, model.intercept_[0]]),
        )
    return model.coef_, model.intercept_


def softmax(features: np.ndarray, coef: np.ndarray, intercept: np.ndarray) -> np.ndarray:
    """Returns the class probabilities of every row of `features`."""
    logits = features @ coef.T + intercept
    logits -= logits.max(axis=1, keepdims=True)
    probabilities = np.exp(logits)
    return probabilities / probabilities.sum(axis=1, keepdims=True)


def pick_threshold(speak: np.ndarray, silent: np.ndarray) -> float:
    """The lowest threshold at which the gate fires on at most the limit of the silent rows."""
    for threshold in THRESHOLDS:
        if (speak[silent] >= threshold).mean() <= FALSE_OPENER_LIMIT:
            return float(threshold)
    return float(THRESHOLDS[-1])


def table(speak: np.ndarray, silent: np.ndarray) -> list[tuple[float, float, float]]:
    """Returns the false opener rate and the coverage at each reported threshold."""
    rows = []
    for threshold in np.arange(0.30, 1.0, REPORT_STEP):
        rows.append(
            (
                round(float(threshold), 2),
                float((speak[silent] >= threshold).mean()),
                float((speak[~silent] >= threshold).mean()),
            )
        )
    return rows


def silent_mask(rows: list[dict], silent: set[str]) -> np.ndarray:
    """Whether each row is a silence class of the preset."""
    return np.array([row["label"] in silent for row in rows])


def gate_targets(rows: list[dict], silent: set[str]) -> np.ndarray:
    """The gate's target of each row: 1 for speak, 0 for silence."""
    return (~silent_mask(rows, silent)).astype(int)


def class_targets(rows: list[dict], classes: list[str]) -> np.ndarray:
    """The position of each row's class in `classes`."""
    index = {label: position for position, label in enumerate(classes)}
    return np.array([index[row["label"]] for row in rows])


def run(
    data: Path,
    out_dir: Path,
    embed: Callable[[list[str]], np.ndarray],
    preset: Path = PRESET,
) -> Trained:
    """Cross-validates the gate threshold on the real rows, then writes both heads to `out_dir`."""
    phrases = ReflexPhrases(preset, long_words=1)
    classes = phrases.labels
    silent = set(phrases.silent)
    folder = data / "reflex"
    synthetic = read_rows(folder / "synthetic.jsonl")
    real = read_rows(folder / "real.jsonl")
    unknown = {row["label"] for row in synthetic + real} - set(classes)
    if unknown:
        raise SystemExit(f"Labels unknown to the preset: {sorted(unknown)}")
    if {row["label"] for row in synthetic} != set(classes):
        raise SystemExit("Every class of the preset needs synthetic rows")

    texts = [row["text"] for row in synthetic + real]
    vectors = embed_windows(texts, folder / "emb.npz", embed)
    real_x = vectors[len(synthetic) :]
    train_gate = np.concatenate([gate_targets(synthetic, silent), gate_targets(real, silent)])
    train_class = np.concatenate(
        [class_targets(synthetic, classes), class_targets(real, classes)]
    )
    real_silent = silent_mask(real, silent)
    groups = [row["conversation_id"] for row in real]

    speak = np.zeros(len(real))
    for train, test in GroupKFold(n_splits=min(FOLDS, len(set(groups)))).split(
        real_x, groups=groups
    ):
        keep = np.concatenate([np.arange(len(synthetic)), len(synthetic) + train])
        coef, intercept = fit(vectors[keep], train_gate[keep])
        speak[test] = softmax(real_x[test], coef, intercept)[:, 1]
    threshold = pick_threshold(speak, real_silent)

    gate_coef, gate_intercept = fit(vectors, train_gate)
    class_coef, class_intercept = fit(vectors, train_class)
    out_dir.mkdir(parents=True, exist_ok=True)
    gate = out_dir / "reflex_gate.npz"
    head = out_dir / "reflex_head.npz"
    np.savez(gate, labels=np.array(GATE_LABELS), coef=gate_coef, intercept=gate_intercept)
    np.savez(head, labels=np.array(classes), coef=class_coef, intercept=class_intercept)
    false_openers = float((speak[real_silent] >= threshold).mean())
    coverage = float((speak[~real_silent] >= threshold).mean())
    return Trained(threshold, false_openers, coverage, table(speak, real_silent), gate, head)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "src/jarvis/reflex")
    args = parser.parse_args()
    embedder = Embedder(EMBED_MODEL, ROOT / "models")
    trained = run(args.data, args.out_dir, embedder.embed_texts)
    print(f"{'threshold':>9s} {'false openers':>14s} {'coverage':>9s}")
    for threshold, false_openers, coverage in trained.table:
        print(f"{threshold:9.2f} {false_openers:14.3f} {coverage:9.3f}")
    print(
        f"chosen {trained.gate_threshold:.3f}: false openers {trained.false_openers:.3f}, "
        f"coverage {trained.coverage:.3f} (lowest threshold with false openers at most 5%)"
    )
    print(f"wrote {trained.gate}")
    print(f"wrote {trained.head}")
    print(f"config: reflex.gate_threshold {trained.gate_threshold:.3f}")


if __name__ == "__main__":
    main()
