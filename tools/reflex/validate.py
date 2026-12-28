"""Deduplicates, votes blind on, relabels and builds the final synthetic rows of reflex v3.

Usage: python -m tools.reflex.validate dedup|votes|build [--data <data folder>]

`dedup` reads `synth_raw.jsonl` and `real.jsonl` and writes `synth_dedup.jsonl`; `votes` appends
three rounds of blind Sonnet votes to `synth_votes.jsonl`; `build` writes `synth.jsonl` and
`synth_stats.json`. All files live in `<data>/reflex/v3/`.
"""

import argparse
import asyncio
import json
import random
import re
from collections import Counter
from pathlib import Path

from tools.reflex.common import FAMILY, ROOT, ask, json_in, stage_prompt, v3_dir

BATCH = 40
MODEL = "claude-sonnet-5-5"
HOMOPHONES = {"their": "there", "there": "their", "to": "too", "too": "to", "its": "it's",
              "it's": "its", "then": "than", "than": "then", "weather": "whether",
              "whether": "weather"}  # fmt: skip


def norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (text or "").lower())).strip()


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


NAMES = "Jarvis|Friday|Nova|Max|Ada|Echo|Iris|Atlas|Juno|Felix|Sage|Orion"
ADDRESS = re.compile(
    rf"\b(?P<pre>(?:Hey|Hi|Hello|Okay|Ok|Thanks|Thank you)[ ,]+)?(?P<name>{NAMES})\b(?=[,.?!;:]|\s*$|(?<=[A-Za-z]) *$)"
    rf"|(?P<pre2>\b(?:Hey|Hi|Hello|Okay|Ok|Thanks|Thank you)[ ,]+)(?P<name2>{NAMES})\b"
)


def mask_names(text: str | None, others: list[str]) -> tuple[str | None, int]:
    """Replaces the assistant-name pool by {A} where a name stands in an address position."""
    if not text:
        return text, 0
    count = 0

    def swap(m: re.Match) -> str:
        nonlocal count
        name = m.group("name") or m.group("name2")
        pre = m.group("pre") or m.group("pre2") or ""
        if name in others:
            return m.group(0)
        before = m.string[: m.start("name") if m.group("name") else m.start("name2")]
        if name == "Friday" and not (not before.strip() or before.rstrip().endswith(",") or pre):
            return m.group(0)
        count += 1
        return f"{pre}{{A}}"

    return ADDRESS.sub(swap, text), count


def dedup(v3: Path) -> None:
    real = {
        norm(r["user"]) for r in read_jsonl(v3 / "real.jsonl") if len(norm(r["user"]).split()) >= 4
    }
    seen, kept, stats = set(), [], Counter()
    for n, row in enumerate(read_jsonl(v3 / "synth_raw.jsonl")):
        row["n"] = n
        stats["generated"] += 1
        for field in ("prev", "user"):
            row[field], k = mask_names(row[field], row["others"])
            stats["name_replacements"] += k
        key = (norm(row["prev"]), norm(row["user"]))
        if key in seen:
            stats["duplicate"] += 1
            continue
        seen.add(key)
        if len(key[1].split()) >= 4 and key[1] in real:
            stats["real_match"] += 1
            continue
        kept.append(row)
    (v3 / "synth_dedup.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept)
    )
    stats["kept"] = len(kept)
    print(dict(stats))
    (v3 / "synth_stats.json").write_text(json.dumps({"dedup": dict(stats)}))


def show(text: str | None) -> str | None:
    return None if text is None else text.replace("{A}", "Jarvis").replace("{U}", "sir")


def load_votes(v3: Path) -> dict[int, list[str]]:
    votes: dict[int, list[str]] = {}
    votes_file = v3 / "synth_votes.jsonl"
    if votes_file.exists():
        for rec in read_jsonl(votes_file):
            votes.setdefault(rec["n"], []).append(rec["label"])
    return votes


async def vote_batch(batch: list[dict], labels: set, system: Path, v3: Path, sem, lock) -> int:
    items = [
        {"i": i, "prev": show(r["prev"]), "user": show(r["user"])} for i, r in enumerate(batch)
    ]
    text = await ask(system, json.dumps(items, ensure_ascii=False), MODEL, "low", sem)
    try:
        answer = json_in(text) if text else None
    except Exception:  # noqa: BLE001
        answer = None
    if not isinstance(answer, list):
        return 0
    lines = []
    for obj in answer:
        if isinstance(obj, dict) and isinstance(obj.get("i"), int) and 0 <= obj["i"] < len(batch):
            if obj.get("label") in labels:
                lines.append(json.dumps({"n": batch[obj["i"]]["n"], "label": obj["label"]}))
    async with lock:
        with (v3 / "synth_votes.jsonl").open("a") as fh:
            fh.write("".join(line + "\n" for line in lines))
    return len(lines)


async def votes(v3: Path) -> None:
    rows = read_jsonl(v3 / "synth_dedup.jsonl")
    system = stage_prompt("validator_system.md", v3)
    labels = set(FAMILY)
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    for rnd in (1, 2, 3):
        for attempt in range(4):
            have = load_votes(v3)
            todo = [
                r
                for r in rows
                if len(have.get(r["n"], [])) == rnd - 1
                and (rnd == 1 or have[r["n"]][0] != r["label"])
            ]
            print(f"round {rnd} attempt {attempt}: {len(todo)} rows", flush=True)
            if not todo:
                break
            random.Random(rnd * 100 + attempt).shuffle(todo)
            batches = [todo[i : i + BATCH] for i in range(0, len(todo), BATCH)]
            await asyncio.gather(*(vote_batch(b, labels, system, v3, sem, lock) for b in batches))


def decide(intended: str, v: list[str]) -> tuple[str, str]:
    """Returns (outcome, label): first, two_of_three, relabel or drop."""
    if v[0] == intended:
        return "first", intended
    if len(v) == 3:
        if v[1:].count(intended) == 2 or v.count(intended) >= 2:
            return "two_of_three", intended
        if len(set(v)) == 1:
            return "relabel", v[0]
    return "drop", intended


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40]


def stt_variants(user: str, rng: random.Random) -> tuple[str, str] | None:
    options = []
    if user.endswith("."):
        options.append((8, "no_final_stop", user[:-1]))
    parts = re.split(r"(?<=[.!?]) ", user)
    if len(parts) >= 2:
        options.append(
            (
                3,
                "run_on",
                (
                    ", ".join(
                        p.rstrip(".!?") if i < len(parts) - 1 else p for i, p in enumerate(parts)
                    )
                ).lower(),
            )
        )
    commas = [m.end() for m in re.finditer(",", user) if m.end() <= len(user) * 2 / 3]
    if commas:
        at = rng.choice(commas)
        filler = rng.choice(["uh", "um"])
        options.append((3, "filler", f"{user[:at]} {filler},{user[at:]}"))
    words = list(re.finditer(r"[A-Za-z']+", user))
    hits = [m for m in words if m.group().lower() in HOMOPHONES]
    if hits:
        m = rng.choice(hits)
        new = HOMOPHONES[m.group().lower()]
        new = new.capitalize() if m.group()[0].isupper() else new
        options.append((1, "homophone", user[: m.start()] + new + user[m.end() :]))
    if not options:
        return None
    pick = rng.choices(options, weights=[o[0] for o in options])[0]
    return pick[1], pick[2]


def build(v3: Path) -> None:
    rows, have, rng = read_jsonl(v3 / "synth_dedup.jsonl"), load_votes(v3), random.Random(7)
    stats = json.loads((v3 / "synth_stats.json").read_text())
    fixes_file = v3 / "synth_hand_fixes.json"
    hand = {}
    if fixes_file.exists():
        hand = {f["id"]: f for f in json.loads(fixes_file.read_text())["fixes"]}
    outcome, pairs, per_class, per_trap = Counter(), Counter(), {}, {}
    final, count = [], 0
    for r in rows:
        v = have.get(r["n"], [])
        if not v:
            outcome["unvoted"] += 1
            continue
        kind, label = decide(r["label"], v)
        for table, key in ((per_class, r["label"]), (per_trap, r["trap"] or "none")):
            table.setdefault(key, Counter())[kind] += 1
        if v[0] != r["label"]:
            pairs[f"{r['label']} -> {v[0]}"] += 1
        outcome[kind] += 1
        if kind == "drop":
            continue
        count += 1
        brief = r["brief"].split("_")[0]
        row = {
            "id": f"s-{count:06d}", "source": "synth",
            "group": f"g-v3-{brief}-{r['call']}-{slug(r['scenario'])}",
            "prev": r["prev"], "user": r["user"], "others": r["others"], "persona": r["persona"],
            "conversation": r["conversation"], "assistant_style": r["assistant_style"],
            "scenario": r["scenario"], "trap": r["trap"], "label": label,
            "family": FAMILY[label], "votes": v, "words": len(r["user"].split()),
        }  # fmt: skip
        if kind == "relabel":
            row["label_gen"] = r["label"]
        if row["id"] in hand:
            fix = hand[row["id"]]
            if row["label"] != fix["from"]:
                raise ValueError(f"{row['id']} is {row['label']}, the fix expects {fix['from']}")
            row["label_hand"], row["label"] = row["label"], fix["to"]
            row["family"] = FAMILY[fix["to"]]
        final.append(row)
    stt = []
    for row in final:
        if row["label"] == "silence_unfinished" or rng.random() >= 0.15:
            continue
        variant = stt_variants(row["user"], rng)
        if variant:
            count += 1
            stt.append(
                {
                    **row,
                    "id": f"s-{count:06d}",
                    "user": variant[1],
                    "stt": variant[0],
                    "words": len(variant[1].split()),
                }
            )
    stats.update(
        outcome=dict(outcome),
        pairs=pairs.most_common(40),
        final=len(final),
        stt=len(stt),
        per_class={k: dict(c) for k, c in per_class.items()},
        per_trap={k: dict(c) for k, c in per_trap.items()},
        stt_kinds=dict(Counter(r["stt"] for r in stt)),
    )
    (v3 / "synth_stats.json").write_text(json.dumps(stats, indent=1))
    (v3 / "synth.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in final + stt)
    )
    print(json.dumps({k: stats[k] for k in ("outcome", "final", "stt", "stt_kinds")}))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["dedup", "votes", "build"])
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args(argv)
    v3 = v3_dir(args.data)
    if args.step == "votes":
        asyncio.run(votes(v3))
    else:
        {"dedup": dedup, "build": build}[args.step](v3)


if __name__ == "__main__":
    main()
