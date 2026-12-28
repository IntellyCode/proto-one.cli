"""Builds test.jsonl: the novel validated rows beside their speech-to-text copies.

Usage: python -m tools.reflex.v31_test_stt [--data <data folder>]

Each clean row gets one copy that carries two to three errors drawn from the measured Parakeet error
model (`research/notes/r16_reflex_v31_parakeet_errors.md`, section 4). Added rows: cut-final
variants (label silence_unfinished) and phantom sentences (label silence_not_for_me).
"""

import json
import random
import re
from collections import Counter
from pathlib import Path

from tools.reflex.common import FAMILY, parse_args, v31_test_dir
from tools.reflex.validate import read_jsonl

NAME_VARIANTS = (
    [("Jervis", 0.75), ("Charles", 0.04), ("Narvis", 0.03), ("Jarve", 0.03), ("Travis", 0.02),
     ("Darvis", 0.02), ("Jorvis", 0.02), ("Charvis", 0.02), ("Jeremy", 0.02), ("Harvis", 0.01),
     ("Javis", 0.01), ("Java is", 0.01), ("Bruce", 0.01), ("James", 0.01)]
)  # fmt: skip
FILLERS = ["uh", "um", "mm-hmm"]
FUNCTION = {"i", "the", "a", "how", "to", "and", "it", "that", "is", "we", "you", "my", "in", "of"}
CONNECTORS = {"and", "but", "so", "of", "the", "to", "a", "that", "because", "or", "with", "if"}
HOMOPHONES = {"their": "there", "there": "their", "to": "too", "too": "to", "its": "it's",
              "weather": "whether", "whether": "weather", "write": "right", "right": "write",
              "no": "know", "know": "no", "two": "to", "four": "for", "for": "four",
              "hear": "here", "here": "hear", "buy": "by", "by": "buy"}  # fmt: skip
PHANTOMS = [
    "Спасибо за просмотр.", "Продолжение следует.", "Это был хороший день.", "Да, конечно.",
    "Thanks for watching.", "The blue door is eating breakfast.", "Subtitles by the community.",
    "He said the table was very quiet today.", "We will see you in the next video.",
    "Спокойной ночи, ребята.", "Bye bye bye.", "The curtains are in the garden again.",
    "Please like and subscribe.", "Это не имеет значения.", "Seven tomatoes on the moon.",
]  # fmt: skip
NUMBER_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
                "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11",
                "twelve": "12", "fifteen": "15", "twenty": "20"}  # fmt: skip
DIGIT_WORDS = {v: k for k, v in NUMBER_WORDS.items()}


def tokens(text: str) -> list[re.Match]:
    return [
        m
        for m in re.finditer(r"[A-Za-z']+", text)
        if not (text[: m.start()].endswith("{") and text[m.end() :].startswith("}"))
    ]


def name_error(user: str, rng: random.Random) -> str | None:
    if "{A}" not in user:
        return None
    variant = rng.choices([v for v, _ in NAME_VARIANTS], [w for _, w in NAME_VARIANTS])[0]
    return user.replace("{A}", variant)


def filler(user: str, rng: random.Random) -> str | None:
    word = rng.choice(FILLERS)
    commas = [m.end() for m in re.finditer(",", user)]
    if commas and rng.random() < 0.7:
        at = rng.choice(commas)
        return f"{user[:at]} {word},{user[at:]}"
    if len(user.split()) >= 4 and rng.random() < 0.5:
        parts = user.split(" ")
        at = rng.randrange(1, len(parts) - 1)
        return " ".join(parts[:at] + [f"{word},"] + parts[at:])
    return f"{word.capitalize()}, {user[0].lower() + user[1:]}" if user[0].isupper() else None


def repeat(user: str, rng: random.Random) -> str | None:
    hits = [m for m in tokens(user) if m.group().lower() in FUNCTION]
    if not hits:
        return None
    m = rng.choice(hits)
    return user[: m.end()] + " " + m.group() + user[m.end() :]


def stutter(user: str, rng: random.Random) -> str | None:
    hits = [m for m in tokens(user) if len(m.group()) >= 4]
    if not hits:
        return None
    m = rng.choice(hits)
    frag = m.group()[: rng.choice([1, 2])].lower()
    return user[: m.start()] + frag + " " + user[m.start() :]


def lowercase(user: str, rng: random.Random) -> str | None:
    if not user[0].isupper() or user.startswith("{"):
        return None
    out = user[0].lower() + user[1:]
    return out[:-1] if out.endswith(".") else out


def stray_stop(user: str, rng: random.Random) -> str | None:
    if len(user.split()) < 8:
        return None
    hits = [m.end() for m in re.finditer(r",", user)]
    if not hits:
        return None
    at = rng.choice(hits)
    rest = user[at:].lstrip()
    if not rest:
        return None
    return user[: at - 1] + ". " + (rest[0].lower() + rest[1:] if rng.random() < 0.5 else rest)


def homophone(user: str, rng: random.Random) -> str | None:
    hits = [m for m in tokens(user) if m.group().lower() in HOMOPHONES]
    if not hits:
        return None
    m = rng.choice(hits)
    new = HOMOPHONES[m.group().lower()]
    return (
        user[: m.start()] + (new.capitalize() if m.group()[0].isupper() else new) + user[m.end() :]
    )


def number(user: str, rng: random.Random) -> str | None:
    hits = [
        m for m in re.finditer(r"\b(\d{1,2})\b|\b(" + "|".join(NUMBER_WORDS) + r")\b", user, re.I)
    ]
    hits = [
        m
        for m in hits
        if (m.group(1) in DIGIT_WORDS) or (m.group(2) and m.group(2).lower() in NUMBER_WORDS)
    ]
    if not hits:
        return None
    m = rng.choice(hits)
    new = DIGIT_WORDS[m.group(1)] if m.group(1) else NUMBER_WORDS[m.group(2).lower()]
    return user[: m.start()] + new + user[m.end() :]


def drop_stop(user: str, rng: random.Random) -> str | None:
    return user[:-1] if user.endswith((".", "?")) else None


def split_word(user: str, rng: random.Random) -> str | None:
    pairs = {
        "deepseek": "deep seek",
        "subagent": "sub agent",
        "everyone": "every one",
        "anyone": "any one",
        "cannot": "can not",
    }
    for k, v in pairs.items():
        if re.search(k, user, re.I):
            return re.sub(k, v, user, count=1, flags=re.I)
    return None


ERRORS = {  # kind: (function, weight)
    "name": (name_error, 6.0), "filler": (filler, 4.0), "repeat": (repeat, 2.5),
    "stutter": (stutter, 1.5), "lowercase": (lowercase, 1.5), "stray_stop": (stray_stop, 1.5),
    "homophone": (homophone, 1.0), "number": (number, 1.0), "drop_stop": (drop_stop, 2.0),
    "split_word": (split_word, 0.3),
}  # fmt: skip
SHORT_OK = {"name", "filler", "drop_stop", "lowercase"}


def make_stt(row: dict, rng: random.Random) -> tuple[str, list[str]] | None:
    user, kinds = row["user"], []
    short = len(user.split()) <= 3
    want = rng.choice([2, 3])
    pool = [k for k in ERRORS if not short or k in SHORT_OK]
    for _ in range(12):
        if len(kinds) >= want:
            break
        avail = [k for k in pool if k not in kinds]
        if not avail:
            break
        kind = rng.choices(avail, [ERRORS[k][1] for k in avail])[0]
        new = ERRORS[kind][0](user, rng)
        if new is not None and new != user and new.strip():
            user, kinds = new, kinds + [kind]
    return (user, kinds) if kinds else None


def cut_final(row: dict, rng: random.Random) -> str | None:
    words = row["user"].split()
    if len(words) < 6 or row["family"] == "silence":
        return None
    cut = rng.choice([1, 2, 3])
    kept = words[: len(words) - cut]
    kept[-1] = kept[-1].rstrip(".?!,")
    if rng.random() < 0.6:
        kept.append(rng.choice(sorted(CONNECTORS)))
    return " ".join(kept)


def build(test: Path) -> None:
    rows = read_jsonl(test / "test_novel.jsonl")
    rng = random.Random(31)
    final, stats = [], Counter()
    count = 0

    def add(base: dict, **extra) -> dict:
        nonlocal count
        count += 1
        keep = (
            "source",
            "group",
            "prev",
            "user",
            "others",
            "persona",
            "conversation",
            "assistant_style",
            "scenario",
            "trap",
            "label",
            "family",
            "votes",
            "brief",
        )
        row = {"id": f"t-{count:06d}", **{k: base[k] for k in keep if k in base}}
        row["source"] = "synth_test"
        row.update(extra)
        row["words"] = len(row["user"].split())
        if "label_gen" in base and base["label_gen"] != base["label"]:
            row["label_gen"] = base["label_gen"]
        final.append(row)
        return row

    for r in rows:
        brief = r["brief"].split("_")[0]
        r["group"] = (
            f"g-v31t-{brief}-{r['call']}-{re.sub(r'[^a-z0-9]+', '-', r['scenario'].lower()).strip('-')[:40]}"
        )
        r["source"] = "synth_test"
        add(r)
        made = make_stt(r, rng)
        if made:
            user, kinds = made
            add(r, user=user, user_clean=r["user"], stt=kinds)
            stats.update(kinds)
            stats["stt_rows"] += 1
        if rng.random() < 0.07:
            cut = cut_final(r, rng)
            if cut:
                add(
                    r,
                    user=cut,
                    user_clean=r["user"],
                    stt=["cut_final"],
                    label="silence_unfinished",
                    family="silence",
                    trap="cut_final",
                )
                stats["cut_final"] += 1
        if rng.random() < 0.01:
            add(
                r,
                user=rng.choice(PHANTOMS),
                prev=None,
                others=[],
                stt=["phantom"],
                label="silence_not_for_me",
                family="silence",
                trap="phantom_stt",
                user_clean="",
                scenario="phantom sentence",
                votes=[],
            )
            stats["phantom"] += 1
    for row in final:
        assert row["family"] == FAMILY[row["label"]]
    (test / "test.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in final)
    )
    clean = [r for r in final if "stt" not in r]
    per_class = Counter(r["label"] for r in clean)
    per_class_stt = Counter(r["label"] for r in final if "stt" in r)
    stt_types = Counter(k for r in final if "stt" in r for k in r["stt"])
    stats_all = json.loads((test / "stats.json").read_text())
    stats_all["final"] = {
        "total": len(final),
        "clean": len(clean),
        "stt": len(final) - len(clean),
        "per_class_clean": dict(per_class),
        "per_class_stt": dict(per_class_stt),
        "stt_types": dict(stt_types),
    }
    (test / "stats.json").write_text(json.dumps(stats_all, indent=1))
    print(json.dumps(stats_all["final"]))


def main(argv: list[str] | None = None) -> None:
    build(v31_test_dir(parse_args(__doc__, argv).data))


if __name__ == "__main__":
    main()
