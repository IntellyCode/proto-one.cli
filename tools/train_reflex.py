"""Trains the reflex head that chooses the opener class of a reply from the owner's words.

The head reads the EmbeddingGemma vector of an utterance's window (`CLASSIFICATION` prefix), and
optionally `log(1 + words)`, and returns a class of config/presets/jarvis.reflex.yaml. Its shape
is a softmax over the vector (`--hidden 0`) or one hidden layer of `--hidden` units (linear, layer
norm, ReLU, dropout 0.2, softmax). Inputs under `<data>/reflex/`:

- `synthetic/*.jsonl`: rows `{"text": ..., "label": <class>}`; every class of the preset needs rows.
  The round-1 generated examples of tools/reflex_examples.py join these rows.
- `real_val.jsonl` and `real_test.jsonl` from tools/build_reflex_dataset.py. The labels come from
  `--labels`, a JSON object of turn id -> class covering every turn row of both files; the draft
  rows are `silence_unfinished`.

The threshold is the lowest value at which false sounds on `real_val` silence rows stay under
`FALSE_SOUND_LIMIT`. The report on `real_test` gives per-class precision and recall of the head's
class, the confusion matrix, the share of speaking-class turns that fire, and the share of silence
rows that fire. The weights go to `--out` (default `<data>/reflex/reflex_head.npz`); the script
prints the `reflex` settings the chosen head needs in config/jarvis.yaml. The embedding window
(`--window-words`, `--window-mode`) must equal `reflex.window_words` and `reflex.window`.

Run: uv run python tools/train_reflex.py --labels <labels.json> [--hidden 256] [--words]
[--window-words 160 --window-mode tail] [--data <data folder>] [--out <weights.npz>]
"""

import argparse
import json
import random
import sys
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import precision_recall_fscore_support
from torch import nn

from jarvis.memory.embedder import CLASSIFICATION, EMBED_MODEL, Embedder
from jarvis.personality.preset import reflex_path
from jarvis.reflex.embed_window import EmbedWindow
from jarvis.reflex.reflex_phrases import ReflexPhrases

sys.path.insert(0, str(Path(__file__).parent))
from reflex_examples import generated  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PRESET = reflex_path(ROOT / "config", "jarvis")
DROPOUT = 0.2
LEARNING_RATE = 1e-2
WEIGHT_DECAY = 1e-4
EPOCHS = 500
FALSE_SOUND_LIMIT = 0.05
THRESHOLDS = np.round(np.arange(0.30, 0.96, 0.01), 2)
SEED = 3
DRAFT_CLASS = "silence_unfinished"
BATCH = 64


def read_rows(path: Path) -> list[dict]:
    """Returns the JSON rows of `path`."""
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def network(width: int, hidden: int, classes: int) -> nn.Module:
    """The linear head when `hidden` is 0, else one hidden layer over the vector."""
    if hidden == 0:
        return nn.Linear(width, classes)
    return nn.Sequential(
        nn.Linear(width, hidden),
        nn.LayerNorm(hidden),
        nn.ReLU(),
        nn.Dropout(DROPOUT),
        nn.Linear(hidden, classes),
    )


def train(features: np.ndarray, labels: list[str], classes: list[str], hidden: int) -> nn.Module:
    """Fits the head on `features` with class-balanced cross entropy, full batch."""
    torch.manual_seed(SEED)
    index = {label: position for position, label in enumerate(classes)}
    target = torch.tensor([index[label] for label in labels])
    counts = torch.bincount(target, minlength=len(classes)).float()
    weight = len(labels) / (len(classes) * counts)
    model = network(features.shape[1], hidden, len(classes))
    optimizer = torch.optim.Adam(model.parameters(), lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY)
    inputs = torch.tensor(features, dtype=torch.float32)
    loss_fn = nn.CrossEntropyLoss(weight=weight)
    model.train()
    for _ in range(EPOCHS):
        optimizer.zero_grad()
        loss_fn(model(inputs), target).backward()
        optimizer.step()
    model.eval()
    return model


def probabilities(model: nn.Module, features: np.ndarray) -> np.ndarray:
    """The class probabilities of every row of `features`."""
    with torch.no_grad():
        return torch.softmax(model(torch.tensor(features, dtype=torch.float32)), dim=1).numpy()


def export(model: nn.Module, hidden: int, classes: list[str], words: bool, path: Path) -> None:
    """Writes the head in the layout `ReflexHead` reads."""
    arrays: dict[str, np.ndarray] = {"labels": np.array(classes), "words_input": np.array(words)}
    last = model
    if hidden:
        first, norm, _, _, last = model
        arrays["hidden_weight"] = first.weight.detach().numpy()
        arrays["hidden_bias"] = first.bias.detach().numpy()
        arrays["norm_gain"] = norm.weight.detach().numpy()
        arrays["norm_bias"] = norm.bias.detach().numpy()
    arrays["coef"] = last.weight.detach().numpy()
    arrays["intercept"] = last.bias.detach().numpy()
    np.savez(path, **arrays)


def fires(
    probs: np.ndarray, classes: list[str], speaking: set[str], threshold: float
) -> np.ndarray:
    """Whether each row fires an opener: its top class speaks and reaches `threshold`."""
    best = probs.argmax(axis=1)
    speaks = np.array([classes[index] in speaking for index in best])
    return speaks & (probs.max(axis=1) >= threshold)


def pick_threshold(
    probs: np.ndarray, classes: list[str], speaking: set[str], silent: np.ndarray
) -> float:
    """The lowest threshold at which false sounds on the silence rows stay under the limit."""
    for threshold in THRESHOLDS:
        if fires(probs[silent], classes, speaking, threshold).mean() < FALSE_SOUND_LIMIT:
            return float(threshold)
    return float(THRESHOLDS[-1])


def embed(embedder: Embedder, window: EmbedWindow, texts: list[str]) -> np.ndarray:
    """The embeddings of the windows of `texts` with the classification prefix, in batches."""
    windows = [CLASSIFICATION + window.cut(text) for text in texts]
    return np.vstack(
        [
            embedder.embed_texts(windows[start : start + BATCH])
            for start in range(0, len(windows), BATCH)
        ]
    )


def features_of(vectors: np.ndarray, texts: list[str], words: bool) -> np.ndarray:
    """The head's input: each vector, then `log(1 + words)` when the head reads the length."""
    if not words:
        return vectors
    counts = np.log1p([len(text.split()) for text in texts]).astype(np.float32)
    return np.hstack([vectors, counts[:, None]])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--hidden", type=int, default=0)
    parser.add_argument("--words", action="store_true")
    parser.add_argument("--window-words", type=int, default=None)
    parser.add_argument("--window-mode", choices=["tail", "head_tail"], default="tail")
    args = parser.parse_args()
    folder = args.data / "reflex"
    out = args.out or folder / "reflex_head.npz"

    # The length selector does not apply here: only the classes and their silence are read.
    phrases = ReflexPhrases(PRESET, long_words=1)
    classes = phrases.labels
    speaking = set(classes) - set(phrases.silent)
    silence = set(phrases.silent)
    if DRAFT_CLASS not in silence:
        raise SystemExit(f"The preset must hold {DRAFT_CLASS} as a silent class")

    synthetic = [
        row for path in sorted((folder / "synthetic").glob("*.jsonl")) for row in read_rows(path)
    ]
    synthetic += [{"text": text, "label": label} for text, label in generated(random.Random(7))]
    unknown = {row["label"] for row in synthetic} - set(classes)
    missing = set(classes) - {row["label"] for row in synthetic}
    if unknown or missing:
        raise SystemExit(
            f"Synthetic classes unknown to the preset: {unknown}; without rows: {missing}"
        )
    labels_by_turn = json.loads(args.labels.read_text())
    val = read_rows(folder / "real_val.jsonl")
    test = read_rows(folder / "real_test.jsonl")
    for row in val + test:
        if row["kind"] == "turn" and row["id"] not in labels_by_turn:
            raise SystemExit(f"Turn {row['id']} has no label in {args.labels}")
    label_of = {
        row["id"]: labels_by_turn[row["id"]] if row["kind"] == "turn" else DRAFT_CLASS
        for row in val + test
    }
    bad = set(label_of.values()) - set(classes)
    if bad:
        raise SystemExit(f"Labels unknown to the preset: {bad}")

    embedder = Embedder(EMBED_MODEL, ROOT / "models")
    window = EmbedWindow(args.window_words, args.window_mode)
    synth_texts = [row["text"] for row in synthetic]
    synth_x = features_of(embed(embedder, window, synth_texts), synth_texts, args.words)
    synth_y = [row["label"] for row in synthetic]
    model = train(synth_x, synth_y, classes, args.hidden)

    val_texts = [row["text"] for row in val]
    test_texts = [row["text"] for row in test]
    val_x = features_of(embed(embedder, window, val_texts), val_texts, args.words)
    test_x = features_of(embed(embedder, window, test_texts), test_texts, args.words)
    val_probs = probabilities(model, val_x)
    val_silent = np.array([label_of[row["id"]] in silence for row in val])
    threshold = pick_threshold(val_probs, classes, speaking, val_silent)

    test_probs = probabilities(model, test_x)
    test_truth = np.array([label_of[row["id"]] for row in test])
    test_silent = np.array([label in silence for label in test_truth])
    fired = fires(test_probs, classes, speaking, threshold)
    guess = np.array(classes)[test_probs.argmax(axis=1)]
    print(f"{len(synthetic)} synthetic rows; real_val {len(val)}, real_test {len(test)}")
    print(f"hidden {args.hidden}, words input {args.words}, window {args.window_words} "
          f"{args.window_mode}; threshold {threshold:.2f} chosen on real_val")  # fmt: skip
    precision, recall, _, support = precision_recall_fscore_support(
        test_truth, guess, labels=classes, zero_division=0
    )
    print(f"{'class':22s} {'precision':>9s} {'recall':>7s} {'support':>8s}")
    for label, p, r, n in zip(classes, precision, recall, support, strict=True):
        print(f"{label:22s} {p:9.2f} {r:7.2f} {n:8d}")
    speaking_rows = np.array([label in speaking for label in test_truth])
    print(f"coverage on real_test speaking-class turns: {fired[speaking_rows].mean():.3f} "
          f"of {int(speaking_rows.sum())}")  # fmt: skip
    print(f"false sounds on real_test silence rows: {fired[test_silent].mean():.3f} "
          f"of {int(test_silent.sum())}")  # fmt: skip
    export(model, args.hidden, classes, args.words, out)
    print(f"wrote {out}")
    print(f"config: reflex.threshold {threshold:.2f}, reflex.window_words {args.window_words}, "
          f"reflex.window {args.window_mode}")  # fmt: skip


if __name__ == "__main__":
    main()
