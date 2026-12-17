"""Trains the reflex's two linear heads over the sentence-segment vector of a finished turn.

The vector is `ReflexFeatures`: the mean of the owner's sentence vectors, the vector of his last
sentence, the vector of the assistant's previous line and the flag for its presence (2,305 values).
The gate is a binary head, silence against speak; the class head is a softmax over every class of
config/presets/jarvis.reflex.yaml, in preset order. Both are logistic regressions with C = 4,
weighted per row by `real_share_weights`: class balance within the synthetic and within the real
rows, the real rows carrying `REAL_SHARE` of the total weight.

Inputs under `<data>/reflex/v3/` (rows of the schema of `tools/reflex/rows.py`):

- `synth.jsonl` and `synth_cut.jsonl`: the synthetic rows and their programmatic unfinished
  prefixes, written by `tools/reflex/drafts_cut.py`, which runs before the trainer; the trainer
  needs `synth_cut.jsonl`.
- `real.jsonl`: the owner's turns, grouped by conversation.
- `train_emb.npz`: the cached embeddings (`texts` and `vec`). The rows are filled as
  `tools/reflex/rows.py` fills them and rendered by `ReflexInput("Jarvis", [])`; every distinct
  text is embedded once, in batches of `BATCH`, and the cache is written back every
  `SAVE_EVERY` batches, so a stopped run resumes.

The gate threshold is the lowest speak probability at which at most 5% of the real silence rows
fire out of fold, rounded up to three decimals. Each fold of a GroupKFold(5) over the real rows'
groups trains both heads on every synthetic row and four real fifths and scores the held-out
fifth, so no conversation trains the head that scores it. The printed table holds the threshold,
the false opener rate, the coverage, and among the fired speaking rows the exact class, the right
promise family and the wrong promise, at the chosen threshold and on a grid of `REPORT_STEP`; the
top speaking class plays its family at `CLASS_THRESHOLD` and the leading family plays below it.
The shipped weights, `reflex_gate.npz` and `reflex_head.npz`, train on every row.

Run: python -m tools.train_reflex [--data <data folder>] [--out-dir <folder>]
"""

import argparse
import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from jarvis.memory.embedder import EMBED_MODEL, Embedder
from jarvis.personality.preset import reflex_path
from jarvis.reflex.reflex import GATE_LABELS
from jarvis.reflex.reflex_features import ReflexFeatures
from jarvis.reflex.reflex_input import ReflexInput
from jarvis.reflex.reflex_phrases import SPEAKING_FAMILIES, ReflexPhrases
from tools.reflex.rows import Row, fill_rows, read_rows

ROOT = Path(__file__).resolve().parents[1]
PRESET = reflex_path(ROOT / "config", "jarvis")
REGULARISATION = 4.0
MAX_ITER = 2000
REAL_SHARE = 0.5
FALSE_OPENER_LIMIT = 0.05
CLASS_THRESHOLD = 0.4
FOLDS = 5
BATCH = 32
SAVE_EVERY = 50
REPORT_START = 0.30
REPORT_STEP = 0.02


@dataclass
class Rates:
    """The out-of-fold rates of a gate threshold on the real rows.

    `false_openers` is the share of silence rows that fire, `coverage` the share of speaking rows
    that fire; `exact`, `family` and `wrong` are shares of the fired speaking rows: the top class
    is the label, the played family is the label's family, the played family is another one.
    """

    threshold: float
    false_openers: float
    coverage: float
    exact: float
    family: float
    wrong: float


@dataclass
class Trained:
    """The result of a run: the chosen threshold's rates, the grid of rates and the weight files."""

    chosen: Rates
    table: list[Rates]
    gate: Path
    head: Path


def embed_texts(
    texts: list[str], cache: Path, embed: Callable[[list[str]], np.ndarray]
) -> dict[str, np.ndarray]:
    """Returns the embedding of every text of `texts`, embedding the texts the cache lacks."""
    known: dict[str, np.ndarray] = {}
    if cache.exists():
        loaded = np.load(cache, allow_pickle=True)
        known = dict(zip(loaded["texts"].tolist(), loaded["vec"], strict=True))
    missing = list(dict.fromkeys(text for text in texts if text not in known))

    def save() -> None:
        np.savez(
            cache, texts=np.array(list(known), dtype=object), vec=np.stack(list(known.values()))
        )

    for number, start in enumerate(range(0, len(missing), BATCH), start=1):
        batch = missing[start : start + BATCH]
        known.update(zip(batch, embed(batch), strict=True))
        if number % SAVE_EVERY == 0:
            save()
    if missing:
        save()
    return known


def balanced(targets: np.ndarray, mask: np.ndarray, size: int) -> np.ndarray:
    """Weights n / (k * count) of the targets in `mask`, 0 elsewhere."""
    out = np.zeros(len(targets))
    counts = np.bincount(targets[mask], minlength=size)
    present = counts > 0
    per_class = np.zeros(size)
    per_class[present] = mask.sum() / (present.sum() * counts[present])
    out[mask] = per_class[targets[mask]]
    return out


def real_share_weights(
    targets: np.ndarray, is_real: np.ndarray, share: float, size: int
) -> np.ndarray:
    """Returns row weights that balance the classes within each source and sum to the row count.

    The real rows carry `share` of the total weight, the synthetic rows the rest.
    """
    out = balanced(targets, is_real, size) + balanced(targets, ~is_real, size)
    for mask, part in ((is_real, share), (~is_real, 1.0 - share)):
        out[mask] *= part * len(targets) / out[mask].sum()
    return out


def fit(
    features: np.ndarray, targets: np.ndarray, weights: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Fits the weighted logistic regression and returns its coefficients and intercepts.

    Each row of the coefficients is one class of `targets` in value order, so the classes of the
    targets must be 0 to n-1. A binary fit becomes two rows, the first one zero.
    """
    model = LogisticRegression(C=REGULARISATION, max_iter=MAX_ITER)
    model.fit(features, targets, sample_weight=weights)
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
    """Returns the lowest threshold, in thousandths, that at most 5% of silence rows reach."""
    scores = np.sort(speak[silent])[::-1]
    allowed = int(FALSE_OPENER_LIMIT * len(scores))
    return min(math.ceil(float(scores[allowed]) * 1000) / 1000, 1.0)


def rates(
    threshold: float,
    speak: np.ndarray,
    silent: np.ndarray,
    exact: np.ndarray,
    right: np.ndarray,
) -> Rates:
    """Returns the `Rates` of firing the rows whose speak score reaches `threshold`."""
    fired = speak >= threshold
    got = fired & ~silent
    count = max(int(got.sum()), 1)
    return Rates(
        threshold,
        float((fired & silent).sum() / silent.sum()),
        float(got.sum() / (~silent).sum()),
        float((got & exact).sum() / count),
        float((got & right).sum() / count),
        float((got & ~right).sum() / count),
    )


def played_families(
    probabilities: np.ndarray, speaking: list[int], families: list[str]
) -> tuple[np.ndarray, np.ndarray]:
    """Returns each row's top speaking class and the family that plays.

    `speaking` holds the class indices of the speaking classes and `families` their families. The
    top class's family plays at `CLASS_THRESHOLD` of the renormalised probabilities; below it the
    family with the highest summed probability plays.
    """
    weights = probabilities[:, speaking]
    weights = weights / weights.sum(axis=1, keepdims=True)
    top = weights.argmax(axis=1)
    names = np.array(families)
    totals = np.stack(
        [weights[:, names == family].sum(axis=1) for family in SPEAKING_FAMILIES], axis=1
    )
    leading = np.array(SPEAKING_FAMILIES)[totals.argmax(axis=1)]
    return top, np.where(weights.max(axis=1) >= CLASS_THRESHOLD, names[top], leading)


def build_features(
    rows: list[Row], vectors: dict[str, np.ndarray], reflex_input: ReflexInput
) -> np.ndarray:
    """Returns the `ReflexFeatures` vector of every filled row."""
    features = ReflexFeatures()
    filled = fill_rows(rows)
    out = []
    for item in filled:
        segments = reflex_input.segments(item.prev, item.user)
        previous = None if segments.previous is None else vectors[segments.previous]
        out.append(features.vector(previous, np.stack([vectors[text] for text in segments.user])))
    return np.stack(out)


def texts_of(rows: list[Row], reflex_input: ReflexInput) -> list[str]:
    """Returns every embedding text of the filled rows."""
    texts = []
    for item in fill_rows(rows):
        segments = reflex_input.segments(item.prev, item.user)
        texts += ([] if segments.previous is None else [segments.previous]) + segments.user
    return texts


def read_training_rows(folder: Path) -> tuple[list[Row], list[Row]]:
    """Returns the synthetic rows (with their cut prefixes) and the real rows of `folder`."""
    synthetic = read_rows(folder / "synth.jsonl") + read_rows(folder / "synth_cut.jsonl")
    return synthetic, read_rows(folder / "real.jsonl")


def run(
    data: Path,
    out_dir: Path,
    embed: Callable[[list[str]], np.ndarray],
    preset: Path = PRESET,
) -> Trained:
    """Cross-validates the gate threshold on the real rows, then writes both heads to `out_dir`."""
    phrases = ReflexPhrases(preset, long_words=1)
    classes = phrases.labels
    silent_classes = set(phrases.silent)
    folder = data / "reflex" / "v3"
    synthetic, real = read_training_rows(folder)
    rows = synthetic + real
    unknown = {row.label for row in rows} - set(classes)
    if unknown:
        raise SystemExit(f"Labels unknown to the preset: {sorted(unknown)}")
    if {row.label for row in synthetic} != set(classes):
        raise SystemExit("Every class of the preset needs synthetic rows")

    reflex_input = ReflexInput("Jarvis", [])
    vectors = embed_texts(texts_of(rows, reflex_input), folder / "train_emb.npz", embed)
    features = build_features(rows, vectors, reflex_input)
    index = {label: position for position, label in enumerate(classes)}
    labels = np.array([index[row.label] for row in rows])
    silent_index = [index[label] for label in classes if label in silent_classes]
    speak_target = (~np.isin(labels, silent_index)).astype(int)
    is_real = np.arange(len(rows)) >= len(synthetic)
    speaking = [index[label] for label in classes if label not in silent_classes]
    families = [phrases.family_of(classes[position]) for position in speaking]

    def train(rows_in: np.ndarray) -> tuple[tuple, tuple]:
        real_in = is_real[rows_in]
        gate = fit(
            features[rows_in],
            speak_target[rows_in],
            real_share_weights(speak_target[rows_in], real_in, REAL_SHARE, 2),
        )
        head = fit(
            features[rows_in],
            labels[rows_in],
            real_share_weights(labels[rows_in], real_in, REAL_SHARE, len(classes)),
        )
        return gate, head

    real_ix = np.flatnonzero(is_real)
    groups = np.array([row.group for row in real])
    speak = np.zeros(len(real))
    probabilities = np.zeros((len(real), len(classes)))
    for train_part, test_part in GroupKFold(n_splits=FOLDS).split(real_ix, groups=groups):
        keep = np.concatenate([np.flatnonzero(~is_real), real_ix[train_part]])
        gate, head = train(keep)
        held = features[real_ix[test_part]]
        speak[test_part] = softmax(held, *gate)[:, 1]
        probabilities[test_part] = softmax(held, *head)

    real_labels = labels[real_ix]
    silent = np.isin(real_labels, silent_index)
    top, played = played_families(probabilities, speaking, families)
    truth = np.array([phrases.family_of(classes[label]) for label in real_labels])
    exact = np.array(speaking)[top] == real_labels
    right = played == truth
    threshold = pick_threshold(speak, silent)
    chosen = rates(threshold, speak, silent, exact, right)
    table = [
        rates(round(float(grid), 2), speak, silent, exact, right)
        for grid in np.arange(REPORT_START, 1.0, REPORT_STEP)
    ]

    gate, head = train(np.arange(len(rows)))
    out_dir.mkdir(parents=True, exist_ok=True)
    gate_path = out_dir / "reflex_gate.npz"
    head_path = out_dir / "reflex_head.npz"
    np.savez(gate_path, labels=np.array(GATE_LABELS), coef=gate[0], intercept=gate[1])
    np.savez(head_path, labels=np.array(classes), coef=head[0], intercept=head[1])
    return Trained(chosen, table, gate_path, head_path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "src/jarvis/reflex")
    args = parser.parse_args()
    embedder = Embedder(EMBED_MODEL, ROOT / "models")
    trained = run(args.data, args.out_dir, embedder.embed_texts)
    print(
        f"{'threshold':>9s} {'false':>7s} {'coverage':>9s} "
        f"{'exact':>7s} {'family':>7s} {'wrong':>7s}"
    )
    for item in [*trained.table, trained.chosen]:
        print(
            f"{item.threshold:9.3f} {item.false_openers:7.3f} {item.coverage:9.3f} "
            f"{item.exact:7.3f} {item.family:7.3f} {item.wrong:7.3f}"
            + ("  <- chosen" if item is trained.chosen else "")
        )
    print(f"wrote {trained.gate}")
    print(f"wrote {trained.head}")
    print(f"config: reflex.gate_threshold {trained.chosen.threshold:.3f}")


if __name__ == "__main__":
    main()
