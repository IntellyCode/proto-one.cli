"""Deduplicates, votes blind on and decides the labels of the independent test set.

Usage: python -m tools.reflex.v31_test_validate dedup | votes | decide [--data <data folder>]
"""

import asyncio
import json
import random
import re
from collections import Counter
from pathlib import Path

from tools.reflex.common import BRIEFS, FAMILY, ask, json_in, parse_args, stage_prompt, v31_test_dir
from tools.reflex.validate import BATCH, MODEL, norm, read_jsonl, show

ASSISTANTS = "Rook|Tamsin|Bastion|Lumen|Tilly|Odin|Quill|Vega|Cassie|Hal"
ADDRESS = re.compile(
    rf"\b(?P<pre>(?:Hey|Hi|Hello|Okay|Ok|Oi|Thanks|Thank you)[ ,]+)?(?P<name>{ASSISTANTS})\b(?=[,.?!;:]|\s*$)"
    rf"|(?P<pre2>\b(?:Hey|Hi|Hello|Okay|Ok|Oi|Thanks|Thank you)[ ,]+)(?P<name2>{ASSISTANTS})\b"
)


def mask_names(text: str | None, others: list[str]) -> tuple[str | None, int]:
    """Replaces an assistant name standing in an address position by {A}."""
    if not text:
        return text, 0
    count = 0

    def swap(m: re.Match) -> str:
        nonlocal count
        name = m.group("name") or m.group("name2")
        if name in others:
            return m.group(0)
        count += 1
        return f"{m.group('pre') or m.group('pre2') or ''}{{A}}"

    return ADDRESS.sub(swap, text), count


def dedup(test: Path) -> None:
    seen, kept, stats = set(), [], Counter()
    for n, row in enumerate(read_jsonl(test / "test_raw.jsonl")):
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
        kept.append(row)
    (test / "test_dedup.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept)
    )
    stats["kept"] = len(kept)
    print(dict(stats))
    (test / "stats.json").write_text(json.dumps({"dedup": dict(stats)}))


def load_votes(test: Path) -> dict[int, list[str]]:
    votes: dict[int, list[str]] = {}
    path = test / "test_votes.jsonl"
    if path.exists():
        for rec in read_jsonl(path):
            votes.setdefault(rec["n"], []).append(rec["label"])
    return votes


async def vote_batch(batch: list[dict], system: Path, path: Path, sem, lock) -> int:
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
    lines = [
        json.dumps({"n": batch[o["i"]]["n"], "label": o["label"]})
        for o in answer
        if isinstance(o, dict) and isinstance(o.get("i"), int) and 0 <= o["i"] < len(batch)
        and o.get("label") in FAMILY
    ]  # fmt: skip
    async with lock:
        with path.open("a") as fh:
            fh.write("".join(line + "\n" for line in lines))
    return len(lines)


async def votes(test: Path) -> None:
    rows = read_jsonl(test / "test_dedup.jsonl")
    system = stage_prompt("validator_system.md", test, BRIEFS / "test")
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    for rnd in (1, 2, 3):
        for attempt in range(4):
            have = load_votes(test)
            todo = [
                r for r in rows
                if len(have.get(r["n"], [])) == rnd - 1
                and (rnd == 1 or have[r["n"]][0] != r["label"])
            ]  # fmt: skip
            print(f"round {rnd} attempt {attempt}: {len(todo)} rows", flush=True)
            if not todo:
                break
            random.Random(rnd * 100 + attempt).shuffle(todo)
            batches = [todo[i : i + BATCH] for i in range(0, len(todo), BATCH)]
            path = test / "test_votes.jsonl"
            await asyncio.gather(*(vote_batch(b, system, path, sem, lock) for b in batches))


def decide_one(intended: str, v: list[str]) -> tuple[str, str]:
    """Returns (outcome, label): first, two_of_three, relabel or drop."""
    if v[0] == intended:
        return "first", intended
    if len(v) == 3:
        if v[1:].count(intended) == 2 or v.count(intended) >= 2:
            return "two_of_three", intended
        if len(set(v)) == 1:
            return "relabel", v[0]
    return "drop", intended


def decide(test: Path) -> None:
    rows, have = read_jsonl(test / "test_dedup.jsonl"), load_votes(test)
    stats = json.loads((test / "stats.json").read_text())
    outcome, pairs, per_class, per_trap, kept = Counter(), Counter(), {}, {}, []
    for r in rows:
        v = have.get(r["n"], [])
        if not v:
            outcome["unvoted"] += 1
            continue
        kind, label = decide_one(r["label"], v)
        for table, key in ((per_class, r["label"]), (per_trap, r["trap"] or "none")):
            table.setdefault(key, Counter())[kind] += 1
        if v[0] != r["label"]:
            pairs[f"{r['label']} -> {v[0]}"] += 1
        outcome[kind] += 1
        if kind == "drop":
            continue
        kept.append({**r, "label_gen": r["label"], "label": label, "family": FAMILY[label],
                     "votes": v, "outcome": kind})  # fmt: skip
    stats.update(
        outcome=dict(outcome), pairs=pairs.most_common(40), valid=len(kept),
        per_class={k: dict(c) for k, c in per_class.items()},
        per_trap={k: dict(c) for k, c in per_trap.items()},
    )  # fmt: skip
    (test / "stats.json").write_text(json.dumps(stats, indent=1))
    (test / "test_valid.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept)
    )
    print(json.dumps({k: stats[k] for k in ("outcome", "valid")}))


def main(argv: list[str] | None = None) -> None:
    args = parse_args(__doc__, argv, ["dedup", "votes", "decide"])
    test = v31_test_dir(args.data)
    if args.step == "votes":
        asyncio.run(votes(test))
    else:
        {"dedup": dedup, "decide": decide}[args.step](test)


if __name__ == "__main__":
    main()
