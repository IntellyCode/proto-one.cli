"""Trains the address classifier that wakes a muted Jarvis.

The classifier reads a heard sentence whose assistant name is replaced by `PLACEHOLDER` and
returns the probability that the sentence speaks to the assistant. It is a logistic regression
on nomic-embed-text vectors (`classification: ` prefix), trained on generated sentences with many
names and on the labelled log sentences in data/name_classifier/labels.json. The script
prints the comma rule's and the classifier's precision and recall on the log sentences under a
grouped two-fold split, then trains on everything and writes models/address_classifier.npz.

Run: uv run python tools/train_address_classifier.py
"""

import json
import random
import re
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_fscore_support

from jarvis.audio.address_classifier import ADDRESS_WEIGHTS, PLACEHOLDER, PREFIX
from jarvis.memory.embedder import EMBED_MODEL, Embedder

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "data" / "name_classifier" / "labels.json"
OUT = ROOT / "models" / ADDRESS_WEIGHTS
SPOKEN = ("jarvis", "jervis", "jarve", "narvis", "jarvi", "jarries", "jarers", "jarbus", "jairus")

NAMES = ["Jarvis", "Nova", "Alex", "Friday", "Max", "Luna", "Atlas", "Iris", "Kai", "Sam",
         "Echo", "Orion", "Mia", "Leo", "Ada", "Juno", "Rex", "Zoe", "Milo", "Vera"]  # fmt: skip
ASKS = ["what time is it", "can you check my calendar", "play some music", "are you there",
        "what's the weather in Munich", "add milk to my reminders", "open the draft",
        "can you hear me", "tell me a joke", "how is the research going", "stop for a second",
        "read me the last email", "is the test done", "take a look at my screen",
        "remind me at eight to call my sister", "good night", "what did you find",
        "start an agent on the brake search", "say hi", "pause the music"]  # fmt: skip
ADDRESS = ["{n}, {a}?", "Hey {n}, {a}.", "{n}.", "{n}?", "Okay {n}, {a}.", "{A}, {n}?",
           "Good morning, {n}.", "Uh {n}, {a}?", "So {n}, {a}.", "{n}, quick one: {a}.",
           "Hey {n}.", "Okay then, {n}, {a}.", "{A}. {n}?", "Um, {n}, {a}?",
           "Right, {n}. {A}."]  # fmt: skip
MENTION = ["I was working with {n} yesterday on the drivetrain.",
           "{n} is doing everything now, research and email.",
           "We should teach {n} to recognise my neighbour.", "Can you tell {n} to stop?",
           "If I say hey {n}, will that solve the problem?", "So, {n} was slow again, right?",
           "Honestly, {n} is the best tool I built.", "Anyway, {n}'s voice is fine now.",
           "Yesterday, {n} sent the wrong email.", "The problem with {n} is the latency.",
           "I just finished a feature for {n}.", "Let's have {n} do something useful.",
           "Did you see what {n} did, Mom?", "Well, {n}, the project, needs more work.",
           "My friend asked whether {n}, the assistant, can cook.",
           "So the decision is made the moment {n} starts replying.",
           "When {n} speaks, nothing should interrupt him.", "I'll ask {n} later, not now.",
           "You know, {n} and I talked about this.", "That's {n}, yeah.",
           "Pay attention to the {n}, can you hear me part.",
           "We talk again tomorrow with {n}.", "It cannot be that {n}, of all things, broke.",
           "Point {n} at the home folder and it works.", "I was dictating to {n} while cooking."]  # fmt: skip  # noqa: E501


def placeholder(text: str) -> str:
    """Replaces every spoken form of the assistant's name with `PLACEHOLDER`."""
    pattern = r"\b(" + "|".join(SPOKEN) + r")\w*"
    return re.sub(pattern, PLACEHOLDER, text, flags=re.IGNORECASE)


def generated(rng: random.Random) -> list[tuple[str, int]]:
    """Addressing and mentioning sentences over many names and asks."""
    rows: list[tuple[str, int]] = []
    for name in NAMES:
        for template in ADDRESS:
            ask = rng.choice(ASKS)
            text = template.format(n=name, a=ask, A=ask[:1].upper() + ask[1:])
            rows.append((text.replace(name, PLACEHOLDER), 1))
        for template in rng.sample(MENTION, 15):
            rows.append((template.format(n=name).replace(name, PLACEHOLDER), 0))
    return rows


def scores(truth: list[int], guess: list[int]) -> tuple[float, float, float]:
    """Precision, recall and F1 of the addressed class."""
    p, r, f, _ = precision_recall_fscore_support(
        truth, guess, average="binary", zero_division=0
    )
    return float(p), float(r), float(f)


def main() -> None:
    rng = random.Random(7)
    embedder = Embedder(EMBED_MODEL, ROOT / "models")
    embedder.load()
    real = json.loads(LABELS.read_text())
    real_text = [placeholder(row["text"]) for row in real]
    real_y = np.array([row["addressed"] for row in real])
    groups = [row["group"] for row in real]
    synth = generated(rng)
    synth_text = [text for text, _ in synth]
    synth_y = np.array([label for _, label in synth])
    vectors = embedder.embed_texts([PREFIX + t for t in real_text + synth_text])
    real_x, synth_x = vectors[: len(real)], vectors[len(real) :]

    comma = [1 if row["comma_rule"] else 0 for row in real]
    print("comma rule on log sentences: P={:.2f} R={:.2f} F1={:.2f}".format(*scores(list(real_y), comma)))  # noqa: E501

    unique = sorted(set(groups))
    rng.shuffle(unique)
    folds = [set(unique[::2]), set(unique[1::2])]
    guess = np.zeros(len(real), dtype=int)
    synth_only = np.zeros(len(real), dtype=int)
    for held in folds:
        test = np.array([g in held for g in groups])
        model = LogisticRegression(max_iter=2000, C=4.0, class_weight="balanced")
        model.fit(np.vstack([synth_x, real_x[~test]]), np.concatenate([synth_y, real_y[~test]]))
        guess[test] = model.predict(real_x[test])
        base = LogisticRegression(max_iter=2000, C=4.0, class_weight="balanced")
        base.fit(synth_x, synth_y)
        synth_only[test] = base.predict(real_x[test])
    print("generated only, on log sentences: P={:.2f} R={:.2f} F1={:.2f}".format(*scores(list(real_y), list(synth_only))))  # noqa: E501
    print("generated + other fold, on held-out log sentences: P={:.2f} R={:.2f} F1={:.2f}".format(*scores(list(real_y), list(guess))))  # noqa: E501

    model = LogisticRegression(max_iter=2000, C=4.0, class_weight="balanced")
    model.fit(np.vstack([synth_x, real_x]), np.concatenate([synth_y, real_y]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    np.savez(OUT, coef=model.coef_[0].astype(np.float32), intercept=np.float32(model.intercept_[0]))
    print(f"wrote {OUT} from {len(synth)} generated and {len(real)} log sentences")


if __name__ == "__main__":
    main()
