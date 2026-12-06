"""Trains the reflex head that chooses the opener class of a reply from the owner's words.

The head is a multinomial logistic regression (balanced classes) on the EmbeddingGemma vector
(`CLASSIFICATION` prefix) of an utterance, over the nine classes of config/presets/
jarvis.reflex.yaml. Training data:

- the generated utterances of tools/reflex_examples.py;
- the owner's turns since 2026-11-26 in `<data>/jarvis.db`, each labelled by the first sentence
  of the assistant turn that answered it (greetings -> greeting; presence checks -> presence;
  acknowledgements, action narrations and completions -> task_ack; "Understood" -> understood;
  thinking openers -> thinking; thanks received -> thanks_received; farewells -> good_night when
  the owner said "night" and goodbye otherwise; every other first sentence and an unanswered turn
  -> silence);
- the unfinished drafts of `<data>/logs/debug*.log`: the transcripts a pause read that the same
  utterance later extended, kept when they end without a sentence mark, labelled silence.

The database and the logs open read-only and their text stays in memory. The script holds out
the owner's data in `FOLDS` folds of 20% each, split by conversation (every row is held out once;
generated utterances train every fold), picks C by the held-out macro F1 of the opener classes,
prints per-class precision and recall, the confusion matrix, the share of held-out unfinished
drafts that fire no opener and the threshold that keeps false openers on held-out silence under
`FALSE_OPENER_LIMIT`, then fits on everything and writes `WEIGHTS`
(src/jarvis/reflex/reflex_head.npz).

`--labels <path>` reads a JSON object of turn_id -> class and labels each owner turn from it
(a turn missing from the file is `silence`); without the option the first-sentence mapping above
applies.

`--out <path>` names the weights file (default `WEIGHTS`).

Run: uv run python tools/train_reflex.py [--data <data folder>] [--labels <labels.json>]
[--out <weights.npz>]
"""

import argparse
import ast
import json
import random
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_fscore_support

from jarvis.memory.embedder import CLASSIFICATION, EMBED_MODEL, Embedder
from jarvis.reflex.reflex_head import WEIGHTS

sys.path.insert(0, str(Path(__file__).parent))
from reflex_examples import generated  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SINCE = datetime(2026, 11, 26).timestamp()
LABELS = [
    "greeting", "presence", "task_ack", "understood", "thinking", "thanks_received",
    "goodbye", "good_night", "silence",
]  # fmt: skip
SILENCE = "silence"
FALSE_OPENER_LIMIT = 0.05
FOLDS = 5
SEED = 3
GRID = (1.0, 4.0, 16.0, 64.0)
THRESHOLDS = np.round(np.arange(0.30, 0.96, 0.01), 2)
FIRST_SENTENCE = re.compile(r"^(.{1,160}?[.?!…:])(\s|$)", re.S)
TRANSCRIPT = re.compile(r"Transcript read: utt=(\S+) words=\d+ at=\S+ text=(.*)$")
RULES = [
    ("greeting", r"^(good (morning|afternoon|evening)|hi|hello|hey|welcome back|morning"
     r"|evening)\b"),
    ("farewell", r"^(good night|goodnight|bye|goodbye|see you|sleep well|take care)\b"),
    ("thanks_received", r"^(you're welcome|you are welcome|any ?time|happy to|my pleasure|glad to"
     r"|pleasure|no problem|gladly|always a pleasure)\b"),
    ("presence", r"^(here\b|yes, i'm here|i'm here|i hear|i can hear|yes, i hear|yes, loud"
     r"|go ahead|i'm listening|listening|ready\b|yes, here|yes, i can hear|yes, you're clear"
     r"|loud and clear|yes, ready)"),
    ("thinking", r"^(hm+|let me (think|see|look|check|find|read|pull|try|trace|get|run|open|go"
     r"|take|work)|one moment|one sec|just a moment|give me|let's see|good question"
     r"|interesting|well\b)"),
    ("task_ack", r"^(on it|will do|of course|sure|okay|ok|alright|right away|certainly"
     r"|absolutely|consider it|got it|noted|roger)\b"),
    ("understood", r"^(understood|i understand|i see|i'll (hold|keep|remember|note|treat|take))\b"),
    ("task_ack", r"^(checking|muting|playing|opening|reloading|reading|searching|looking|setting"
     r"|starting|stopping|writing|sending|pausing|launching|pulling|running|listing|saving|adding"
     r"|reminding|turning|switching|taking|drafting|updating|fetching|loading|finding|calling"
     r"|creating|closing|resuming|skipping|unmuting|waking|rewinding|asking|fixing|testing"
     r"|scheduling|deleting|removing)\b"),
    ("task_ack", r"^(done|saved|stopped|reloaded|sent|muted|paused|played|opened|set|added"
     r"|started|created|deleted|removed|finished|all set|it's done|updated|written)\b"),
    ("task_ack", r"^(trying (it )?again|trying the|one more try)\b"),
]  # fmt: skip


def first_sentence(text: str) -> str:
    """The text up to its first sentence mark, at most 160 characters."""
    text = text.strip()
    found = FIRST_SENTENCE.match(text)
    return found.group(1) if found else text[:160]


def opener_label(opener: str, owner: str) -> str:
    """The class of an assistant turn's first sentence, given what the owner said."""
    head = re.sub(r"[.,!?…:;]+$", "", opener.lower().lstrip(" \"“"))
    for label, pattern in RULES:
        if re.match(pattern, head):
            if label == "farewell":
                return "good_night" if "night" in owner.lower() else "goodbye"
            return label
    return SILENCE


def owner_turns(
    data: Path, labels: dict[str, str] | None = None
) -> list[tuple[str, str, str]]:
    """The owner's turns since `SINCE` as (conversation, text, label), read-only.

    `labels` maps turn ids to classes; without it the first sentence of the answer decides.
    """
    database = sqlite3.connect(f"file:{data / 'jarvis.db'}?mode=ro", uri=True)
    rows = database.execute(
        "SELECT conversation_id, speaker, text, turn_id FROM turns WHERE t_start >= ? "
        "AND off_record = 0 ORDER BY conversation_id, t_start",
        (SINCE,),
    ).fetchall()
    database.close()
    turns = []
    for index, (conversation, speaker, text, turn_id) in enumerate(rows):
        if speaker != "user" or not text.strip():
            continue
        following = rows[index + 1] if index + 1 < len(rows) else None
        answered = (
            following is not None and following[0] == conversation and following[1] == "assistant"
        )
        if labels is not None:
            label = labels.get(turn_id, SILENCE)
        else:
            label = opener_label(first_sentence(following[2]), text) if answered else SILENCE
        turns.append((conversation, text.strip(), label))
    return turns


def utterance_conversations(data: Path) -> dict[str, str]:
    """The conversation of each utterance id the turns table knows, read-only."""
    database = sqlite3.connect(f"file:{data / 'jarvis.db'}?mode=ro", uri=True)
    rows = database.execute(
        "SELECT utterance_id, conversation_id FROM turns WHERE utterance_id IS NOT NULL"
    ).fetchall()
    database.close()
    return dict(rows)


def unfinished_drafts(data: Path, conversations: dict[str, str]) -> list[tuple[str, str]]:
    """The drafts a pause read that the utterance later extended, as (conversation, text).

    A draft counts when it ends without a sentence mark.
    """
    reads: dict[str, list[str]] = defaultdict(list)
    for log in sorted((data / "logs").glob("debug*.log")):
        for line in log.read_text(errors="replace").splitlines():
            found = TRANSCRIPT.search(line)
            if found is None:
                continue
            text = ast.literal_eval(found.group(2)).strip()
            if text and (not reads[found.group(1)] or reads[found.group(1)][-1] != text):
                reads[found.group(1)].append(text)
    drafts = []
    for utterance, texts in reads.items():
        for earlier, later in zip(texts, texts[1:], strict=False):
            if later != earlier and later.startswith(earlier[:20]) and earlier[-1] not in ".?!":
                drafts.append((conversations.get(utterance, utterance), earlier))
    return list(dict.fromkeys(drafts))


def embed(embedder: Embedder, texts: list[str]) -> np.ndarray:
    """The embeddings of `texts` with the classification prefix, 64 at a time."""
    parts = [
        embedder.embed_texts([CLASSIFICATION + text for text in texts[start : start + 64]])
        for start in range(0, len(texts), 64)
    ]
    return np.vstack(parts)


def head(c: float) -> LogisticRegression:
    """The softmax head."""
    return LogisticRegression(C=c, class_weight="balanced", max_iter=4000)


def held_out(
    x: np.ndarray, y: np.ndarray, synth_x: np.ndarray, synth_y: np.ndarray,
    groups: list[str], c: float,
) -> tuple[np.ndarray, list[str]]:  # fmt: skip
    """Held-out class probabilities of every owner row, and the class order of the columns."""
    unique = sorted(set(groups))
    random.Random(SEED).shuffle(unique)
    fold = {group: index % FOLDS for index, group in enumerate(unique)}
    folds = np.array([fold[group] for group in groups])
    probabilities = np.zeros((len(y), len(LABELS)))
    classes: list[str] = []
    for held in range(FOLDS):
        test = folds == held
        model = head(c).fit(np.vstack([synth_x, x[~test]]), np.concatenate([synth_y, y[~test]]))
        classes = [str(label) for label in model.classes_]
        probabilities[test] = model.predict_proba(x[test])
    return probabilities, classes


def fires(probabilities: np.ndarray, classes: list[str], threshold: float) -> np.ndarray:
    """Whether each row fires an opener: a non-silence class at or above `threshold`."""
    best = probabilities.argmax(axis=1)
    names = np.array(classes)[best]
    return (names != SILENCE) & (probabilities.max(axis=1) >= threshold)


def pick_threshold(probabilities: np.ndarray, classes: list[str], silent: np.ndarray) -> float:
    """The lowest threshold that keeps false openers on silence rows under the limit."""
    for threshold in THRESHOLDS:
        if fires(probabilities[silent], classes, threshold).mean() < FALSE_OPENER_LIMIT:
            return float(threshold)
    return float(THRESHOLDS[-1])


def opener_recall(truth: np.ndarray, guess: np.ndarray) -> float:
    """Macro recall over the eight opener classes."""
    return float(
        precision_recall_fscore_support(
            truth, guess, labels=LABELS[:-1], average="macro", zero_division=0
        )[1]
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--labels", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=WEIGHTS)
    args = parser.parse_args()
    data = args.data
    labels_by_turn = json.loads(args.labels.read_text()) if args.labels else None
    turns = owner_turns(data, labels_by_turn)
    drafts = unfinished_drafts(data, utterance_conversations(data))
    synthetic = generated(random.Random(7))
    texts = [text for _, text, _ in turns] + [text for _, text in drafts]
    labels = [label for _, _, label in turns] + [SILENCE] * len(drafts)
    groups = [group for group, _, _ in turns] + [group for group, _ in drafts]
    finished = np.array([True] * len(turns) + [False] * len(drafts))
    counts = {label: labels.count(label) for label in LABELS}
    print(f"{len(turns)} owner turns, {len(drafts)} unfinished drafts, {len(set(groups))} "
          f"conversations, {len(synthetic)} generated; real labels {counts}")  # fmt: skip
    embedder = Embedder(EMBED_MODEL, ROOT / "models")
    real_x = embed(embedder, texts)
    synth_x = embed(embedder, [text for text, _ in synthetic])
    real_y, synth_y = np.array(labels), np.array([label for _, label in synthetic])

    best = (-1.0, GRID[0], np.zeros(0), [])
    for c in GRID:
        probabilities, classes = held_out(real_x, real_y, synth_x, synth_y, groups, c)
        guess = np.array(classes)[probabilities.argmax(axis=1)]
        score = precision_recall_fscore_support(
            real_y, guess, labels=LABELS[:-1], average="macro", zero_division=0
        )[2]
        print(f"C={c:<5} held-out macro F1 over the opener classes: {score:.3f}")
        if score > best[0]:
            best = (float(score), c, probabilities, classes)
    _, best_c, probabilities, classes = best
    print(f"chosen C={best_c}")
    truth = real_y
    threshold = pick_threshold(probabilities, classes, truth == SILENCE)
    fired = fires(probabilities, classes, threshold)
    guess = np.where(fired, np.array(classes)[probabilities.argmax(axis=1)], SILENCE)
    print(f"held-out {FOLDS} folds: {len(truth)} rows; threshold {threshold:.2f}")
    p, r, _, n = precision_recall_fscore_support(truth, guess, labels=LABELS, zero_division=0)
    print(f"{'class':16s} {'precision':>9s} {'recall':>7s} {'support':>8s}")
    for label, pi, ri, ni in zip(LABELS, p, r, n, strict=True):
        print(f"{label:16s} {pi:9.2f} {ri:7.2f} {ni:8d}")
    print("confusion matrix (rows truth, columns guess):")
    print(" " * 16 + " ".join(f"{label[:6]:>6s}" for label in LABELS))
    for label in LABELS:
        row = [int(((truth == label) & (guess == other)).sum()) for other in LABELS]
        print(f"{label:16s}" + " ".join(f"{count:6d}" for count in row))
    print(f"macro recall over the opener classes: {opener_recall(truth, guess):.3f}")
    silent = truth == SILENCE
    unfinished = ~finished
    print(f"false openers on held-out silence: {fired[silent].mean():.3f} of {int(silent.sum())}")
    print(f"unfinished drafts judged silence: {(~fired[unfinished]).mean():.3f} of "
          f"{int(unfinished.sum())}")  # fmt: skip
    for at in (0.5, 0.6, 0.7):
        rate = fires(probabilities[silent], classes, at).mean()
        print(f"threshold {at}: false openers {rate:.3f}")

    final = head(best_c).fit(np.vstack([synth_x, real_x]), np.concatenate([synth_y, real_y]))
    np.savez(
        args.out,
        coef=final.coef_.astype(np.float32),
        intercept=final.intercept_.astype(np.float32),
        labels=np.array(list(final.classes_)),
    )
    print(f"wrote {args.out} (classes {list(final.classes_)})")


if __name__ == "__main__":
    main()
