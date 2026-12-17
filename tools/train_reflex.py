"""Trains the reflex's two heads over the sentence-segment vector of a finished turn.

The vector is `ReflexFeatures`: the mean, the last and the maximum of the owner's sentence
vectors, the vector of the assistant's previous line and the flag for its presence (3,073 values).
Both heads read one hidden layer of `HIDDEN` units with GELU and a dropout of `DROPOUT`: the gate
is a binary head, silence against speak; the class head is a softmax over every class of
config/presets/jarvis.reflex.yaml, in preset order. The two share the hidden layer while training
and each weight file carries its own copy. AdamW at `LEARNING_RATE` trains up to `MAX_EPOCHS`
epochs in batches of `STEP_BATCH`; the loss weights each row by `real_share_weights`: class balance
within the synthetic and within the real rows, the real rows carrying `REAL_SHARE` of the total
weight. A tenth of the synthetic groups stops the training early after `PATIENCE` epochs without
improvement of their loss.

Inputs under `<data>/reflex/v31/` (rows of the schema of `tools/reflex/rows.py`):

- `synth_sharp.jsonl`, `synth_cut.jsonl`, `synth_twins.jsonl` and `synth_long.jsonl`: the
  synthetic rows, written by the v3.1 steps of `tools/reflex/README.md`.
- `real_sharp.jsonl`: the owner's turns, grouped by conversation.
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
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as functional
from loguru import logger
from sklearn.model_selection import GroupKFold
from torch import nn

from jarvis.memory.embedder import EMBED_MODEL, Embedder
from jarvis.personality.preset import reflex_path
from jarvis.reflex.reflex import GATE_LABELS
from jarvis.reflex.reflex_features import ReflexFeatures
from jarvis.reflex.reflex_input import ReflexInput
from jarvis.reflex.reflex_phrases import SPEAKING_FAMILIES, ReflexPhrases
from tools.reflex.rows import Row, fill_rows, read_rows

ROOT = Path(__file__).resolve().parents[1]
PRESET = reflex_path(ROOT / "config", "jarvis")
HIDDEN = 256
DROPOUT = 0.2
WEIGHT_DECAY = 0.01
LEARNING_RATE = 1e-3
STEP_BATCH = 256
MAX_EPOCHS = 40
PATIENCE = 4
VAL_FRACTION = 0.1
SEED = 0
THREADS = 4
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


class TwoHeads(nn.Module):
    """One hidden layer with GELU and dropout, read by a gate unit and a class layer."""

    def __init__(self, width: int, classes: int) -> None:
        super().__init__()
        self.hidden = nn.Linear(width, HIDDEN)
        self.drop = nn.Dropout(DROPOUT)
        self.classes = nn.Linear(HIDDEN, classes)
        self.gate = nn.Linear(HIDDEN, 1)

    def forward(self, features: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """Returns the gate logits and the class logits of `features`."""
        hidden = self.drop(functional.gelu(self.hidden(features)))
        return self.gate(hidden).squeeze(-1), self.classes(hidden)


def class_weights(labels: np.ndarray, size: int) -> torch.Tensor:
    """Returns the weights n / (k * count) per class, 0 for a class without rows."""
    counts = np.bincount(labels, minlength=size)
    present = counts > 0
    out = np.zeros(size, dtype=np.float32)
    out[present] = counts.sum() / (present.sum() * counts[present])
    return torch.from_numpy(out)


def fit(
    features: np.ndarray,
    labels: np.ndarray,
    is_real: np.ndarray,
    groups: np.ndarray,
    silent_index: list[int],
    size: int,
) -> TwoHeads:
    """Trains `TwoHeads` on the rows and returns the net of the epoch with the lowest loss.

    A tenth of the synthetic groups (drawn with `SEED`) is held out and decides the early stop.
    The training loss weights each row by `real_share_weights`, per class and per gate
    side; the stopping loss weights the classes evenly and the gate sides as they come.
    """
    rng = np.random.default_rng(SEED)
    torch.manual_seed(SEED)
    names = np.unique(groups[~is_real])
    held = rng.choice(names, max(1, int(len(names) * VAL_FRACTION)), replace=False)
    in_val = np.isin(groups, held) & ~is_real
    fit_ix, val_ix = np.flatnonzero(~in_val), np.flatnonzero(in_val)
    speak = (~np.isin(labels, silent_index)).astype(np.float32)
    row_class = np.zeros(len(labels), dtype=np.float32)
    row_gate = np.zeros(len(labels), dtype=np.float32)
    reals = is_real[fit_ix]
    row_class[fit_ix] = real_share_weights(labels[fit_ix], reals, REAL_SHARE, size)
    row_gate[fit_ix] = real_share_weights(speak[fit_ix].astype(int), reals, REAL_SHARE, 2)
    stop_weights = class_weights(labels[fit_ix], size)
    x = torch.from_numpy(features)
    y = torch.from_numpy(labels)
    target = torch.from_numpy(speak)
    net = TwoHeads(features.shape[1], size)
    optimiser = torch.optim.AdamW(net.parameters(), LEARNING_RATE, weight_decay=WEIGHT_DECAY)

    def train_loss(ix: np.ndarray) -> torch.Tensor:
        gate, logits = net(x[ix])
        w_class, w_gate = torch.from_numpy(row_class[ix]), torch.from_numpy(row_gate[ix])
        class_loss = (w_class * functional.cross_entropy(logits, y[ix], reduction="none")).sum()
        gate_loss = (
            w_gate * functional.binary_cross_entropy_with_logits(gate, target[ix], reduction="none")
        ).sum()
        return class_loss / w_class.sum() + gate_loss / w_gate.sum()

    def stop_loss(ix: np.ndarray) -> float:
        gate, logits = net(x[ix])
        loss = functional.cross_entropy(logits, y[ix], weight=stop_weights)
        return float(loss + functional.binary_cross_entropy_with_logits(gate, target[ix]))

    best, state, stale = float("inf"), None, 0
    epochs = 0
    for _ in range(MAX_EPOCHS):
        epochs += 1
        net.train()
        order = rng.permutation(fit_ix)
        for start in range(0, len(order), STEP_BATCH):
            optimiser.zero_grad()
            train_loss(order[start : start + STEP_BATCH]).backward()
            optimiser.step()
        net.eval()
        with torch.no_grad():
            total = sum(
                stop_loss(val_ix[start : start + 1024]) * len(val_ix[start : start + 1024])
                for start in range(0, len(val_ix), 1024)
            ) / len(val_ix)
        if total < best:
            best, stale, state = total, 0, {k: v.clone() for k, v in net.state_dict().items()}
        else:
            stale += 1
            if stale >= PATIENCE:
                break
    logger.info("trained {} rows for {} epochs, stopping loss {:.4f}", len(fit_ix), epochs, best)
    net.load_state_dict(state)
    return net.eval()


def predict(net: TwoHeads, features: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Returns the speak probability and the class probabilities of every row of `features`."""
    speak, probabilities = [], []
    with torch.no_grad():
        for start in range(0, len(features), 1024):
            gate, logits = net(torch.from_numpy(features[start : start + 1024]))
            speak.append(torch.sigmoid(gate).numpy())
            probabilities.append(torch.softmax(logits, 1).numpy())
    return np.concatenate(speak), np.concatenate(probabilities)


def write_heads(net: TwoHeads, classes: list[str], gate_path: Path, head_path: Path) -> None:
    """Writes the gate and the class head as `ReflexHead` weight files.

    The gate's two rows are zeros and the gate unit, so that the softmax over them is the sigmoid
    of the gate logit.
    """
    w1 = net.hidden.weight.detach().numpy()
    b1 = net.hidden.bias.detach().numpy()
    gate_coef = net.gate.weight.detach().numpy()
    gate_bias = net.gate.bias.detach().numpy()
    np.savez(
        gate_path,
        labels=np.array(GATE_LABELS),
        w1=w1,
        b1=b1,
        coef=np.vstack([np.zeros_like(gate_coef), gate_coef]),
        intercept=np.concatenate([np.zeros(1, dtype=np.float32), gate_bias]),
    )
    np.savez(
        head_path,
        labels=np.array(classes),
        w1=w1,
        b1=b1,
        coef=net.classes.weight.detach().numpy(),
        intercept=net.classes.bias.detach().numpy(),
    )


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
    """Returns the synthetic rows (sharp, cut, twins, long) and the real rows of `folder`."""
    synthetic = [
        row
        for name in ("synth_sharp", "synth_cut", "synth_twins", "synth_long")
        for row in read_rows(folder / f"{name}.jsonl")
    ]
    return synthetic, read_rows(folder / "real_sharp.jsonl")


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
    folder = data / "reflex" / "v31"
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
    is_real = np.arange(len(rows)) >= len(synthetic)
    speaking = [index[label] for label in classes if label not in silent_classes]
    families = [phrases.family_of(classes[position]) for position in speaking]

    groups_all = np.array([row.group for row in rows])

    def train(rows_in: np.ndarray) -> TwoHeads:
        return fit(
            features[rows_in],
            labels[rows_in],
            is_real[rows_in],
            groups_all[rows_in],
            silent_index,
            len(classes),
        )

    real_ix = np.flatnonzero(is_real)
    groups = groups_all[real_ix]
    speak = np.zeros(len(real))
    probabilities = np.zeros((len(real), len(classes)))
    for number, (train_part, test_part) in enumerate(
        GroupKFold(n_splits=FOLDS).split(real_ix, groups=groups), start=1
    ):
        tick = time.perf_counter()
        keep = np.concatenate([np.flatnonzero(~is_real), real_ix[train_part]])
        net = train(keep)
        speak[test_part], probabilities[test_part] = predict(net, features[real_ix[test_part]])
        logger.info("fold {}/{} took {:.0f} s", number, FOLDS, time.perf_counter() - tick)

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

    net = train(np.arange(len(rows)))
    out_dir.mkdir(parents=True, exist_ok=True)
    gate_path = out_dir / "reflex_gate.npz"
    head_path = out_dir / "reflex_head.npz"
    write_heads(net, classes, gate_path, head_path)
    return Trained(chosen, table, gate_path, head_path)


def main() -> None:
    torch.set_num_threads(THREADS)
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
