"""Contrastive twins: generation through Haiku, dedup, sharp blind votes, final rows.

Usage: twins.py gen | dedup | votes | build
Writes twins_raw.jsonl, twins_dedup.jsonl, twins_votes.jsonl and synth_twins.jsonl in data/reflex/v31.
"""

import asyncio
import json
import random
import sys
from collections import Counter

from tools.reflex.common import BRIEFS, FAMILY, ask, json_in, stage_prompt
from tools.reflex.v31_sharp import run
from tools.reflex.v31_vote import V31, load, read_jsonl

FAMILY["silence_backchannel"] = "silence"
GEN_MODEL = "claude-haiku-5-5"
FIELDS = ("prev", "user", "others", "scenario", "label", "trap")
OWN = {
    "task_action", "task_lookup", "task_delegate", "statement", "clarify", "quick_question",
    "correction", "understood", "pushback",
}  # fmt: skip
RAW, DEDUP, VOTES, OUT = (V31 / n for n in ("twins_raw.jsonl", "twins_dedup.jsonl", "twins_votes.jsonl", "synth_twins.jsonl"))
TEST = V31.parent / "v31_test" / "test.jsonl"


def valid(item: object) -> bool:
    return (
        isinstance(item, dict) and all(f in item for f in FIELDS)
        and isinstance(item["user"], str) and item["user"].strip() != "" and item["label"] in OWN
    )  # fmt: skip


async def gen_call(entry: dict, call: int, sem, lock) -> None:
    rng = random.Random(250000 + call)
    persona, conversation = rng.choice(entry["persona"]), rng.choice(entry["conversation"])
    style = rng.choice(entry["assistant_style"])
    prompt = (
        (BRIEFS / entry["brief"]).read_text()
        .replace("<<PERSONA>>", persona).replace("<<CONVERSATION>>", conversation)
        .replace("<<STYLE>>", style)
    )  # fmt: skip
    text = await ask(stage_prompt("gen_system.md", V31), prompt, GEN_MODEL, "low", sem)
    try:
        items = json_in(text) if text else None
    except Exception:  # noqa: BLE001
        items = None
    kept = [i for i in items if valid(i)] if isinstance(items, list) else []
    async with lock:
        with RAW.open("a") as fh:
            for item in kept:
                row = {f: item[f] for f in FIELDS}
                row.update(brief=entry["brief"], call=call, persona=persona,
                           conversation=conversation, assistant_style=style)  # fmt: skip
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"call {call}: {len(kept)} kept", flush=True)


async def gen() -> None:
    entry = json.loads((BRIEFS / "manifest_twins.json").read_text())[0]
    done = {r["call"] for r in read_jsonl(RAW)} if RAW.exists() else set()
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    await asyncio.gather(*(gen_call(entry, c, sem, lock) for c in range(entry["calls"]) if c not in done))


def dedup() -> None:
    """Keeps the rows that are new to the training and the test rows.

    Assistant names are masked first; a dropped row repeats a (prev, user) pair, a training row or
    a test `user` text of three words or more.
    """
    from tools.reflex.validate import mask_names, norm

    train = {(norm(r["prev"]), norm(r["user"])) for r in read_jsonl(V31 / "synth.jsonl")}
    test_users = {norm(r["user"]) for r in read_jsonl(TEST)}
    seen, kept, stats = set(), [], Counter()
    for row in read_jsonl(RAW):
        stats["raw"] += 1
        for field in ("prev", "user"):
            row[field], _ = mask_names(row[field], row["others"])
        key = (norm(row["prev"]), norm(row["user"]))
        if key in train or key in seen:
            stats["duplicate"] += 1
            continue
        if key[1] in test_users and len(key[1].split()) >= 3:
            stats["test_match"] += 1
            continue
        seen.add(key)
        kept.append(row)
    DEDUP.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept))
    stats["kept"] = len(kept)
    print(dict(stats))


def rows() -> list[dict]:
    return [{**r, "key": f"t:{n}"} for n, r in enumerate(read_jsonl(DEDUP))]


def build() -> None:
    from tools.reflex.validate import slug

    votes, outcome, out = load(VOTES), Counter(), []
    for n, r in enumerate(read_jsonl(DEDUP)):
        v, gen_label = votes.get(f"t:{n}", []), r["label"]
        if not v:
            outcome["unvoted"] += 1
            continue
        if v[0] == gen_label:
            kind, label = "first", gen_label
        elif len(v) == 3 and v.count(gen_label) >= 2:
            kind, label = "two_of_three", gen_label
        elif len(v) == 3 and len(set(v)) == 1:
            kind, label = "relabel", v[0]
        else:
            kind, label = "drop", gen_label
        outcome[kind] += 1
        if kind == "drop":
            continue
        row = {
            "id": f"tw-{len(out) + 1:06d}", "source": "synth",
            "group": f"g-v31-25-{r['call']}-{slug(r['scenario'])}",
            "prev": r["prev"], "user": r["user"], "others": r["others"], "persona": r["persona"],
            "conversation": r["conversation"], "assistant_style": r["assistant_style"],
            "scenario": r["scenario"], "trap": "twin", "label": label, "family": FAMILY[label],
            "votes": v, "words": len(r["user"].split()),
        }  # fmt: skip
        if kind == "relabel":
            row["label_gen"] = gen_label
        out.append(row)
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    print(dict(outcome), {"kept": len(out)}, dict(Counter(r["label"] for r in out)))


if __name__ == "__main__":
    step = sys.argv[1]
    if step == "votes":
        asyncio.run(run(rows(), VOTES, (1, 2, 3), True))
    else:
        {"gen": lambda: asyncio.run(gen()), "dedup": dedup, "build": build}[step]()
