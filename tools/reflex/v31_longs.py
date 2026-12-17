"""Long spoken turns: generation through Haiku, dedup, sharp blind votes, final rows (cap 1,500).

Usage: longs.py gen | dedup | votes | build
Writes longs_raw.jsonl, longs_dedup.jsonl, longs_votes.jsonl and synth_long.jsonl in data/reflex/v31.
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
SPEAKING = {c for c in FAMILY if FAMILY[c] != "silence"}
EXTRA = ["task_delegate", "sympathy", "opinion_request", "deep_question", "go_ahead", "status_question",
         "reminder", "stop_enough", "praise", "thanks"]  # fmt: skip
MIN_WORDS, MAX_WORDS, CAP = 41, 300, 1500
RAW, DEDUP, VOTES, OUT = (V31 / n for n in ("longs_raw.jsonl", "longs_dedup.jsonl", "longs_votes.jsonl", "synth_long.jsonl"))
TEST = V31.parent / "v31_test" / "test.jsonl"
TRAIN = ("synth.jsonl", "synth_cut.jsonl", "synth_twins.jsonl", "synth_sharp.jsonl")


def valid(item: object) -> bool:
    return (
        isinstance(item, dict) and all(f in item for f in FIELDS)
        and isinstance(item["user"], str) and item["user"].strip() != "" and item["label"] in SPEAKING
    )  # fmt: skip


async def gen_call(entry: dict, call: int, sem, lock) -> None:
    rng = random.Random(260000 + call)
    persona, conversation = rng.choice(entry["persona"]), rng.choice(entry["conversation"])
    style, extra = rng.choice(entry["assistant_style"]), EXTRA[call % len(EXTRA)]
    prompt = (
        (BRIEFS / entry["brief"]).read_text()
        .replace("<<PERSONA>>", persona).replace("<<CONVERSATION>>", conversation)
        .replace("<<STYLE>>", style).replace("<<EXTRA>>", extra)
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
    entry = json.loads((BRIEFS / "manifest_long.json").read_text())[0]
    done = {r["call"] for r in read_jsonl(RAW)} if RAW.exists() else set()
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    await asyncio.gather(*(gen_call(entry, c, sem, lock) for c in range(entry["calls"]) if c not in done))


def dedup() -> None:
    """Keeps the rows of 41 to 300 words that are new to the training and the test rows.

    Assistant names are masked first; a kept row repeats no training pair, no training `user`
    text and no test `user` text.
    """
    from tools.reflex.validate import mask_names, norm

    pairs, users = set(), set()
    for name in TRAIN:
        for r in read_jsonl(V31 / name):
            pairs.add((norm(r["prev"]), norm(r["user"])))
            users.add(norm(r["user"]))
    users |= {norm(r["user"]) for r in read_jsonl(TEST)}
    seen, kept, stats = set(), [], Counter()
    for row in read_jsonl(RAW):
        stats["raw"] += 1
        for field in ("prev", "user"):
            row[field], _ = mask_names(row[field], row["others"])
        words = len(row["user"].split())
        key = (norm(row["prev"]), norm(row["user"]))
        if not MIN_WORDS <= words <= MAX_WORDS:
            stats["length"] += 1
        elif key in pairs or key in seen or key[1] in users:
            stats["duplicate"] += 1
        else:
            seen.add(key)
            kept.append(row)
    DEDUP.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept))
    stats["kept"] = len(kept)
    print(dict(stats))


def build() -> None:
    from tools.reflex.validate import slug

    votes, outcome, rows = load(VOTES), Counter(), []
    for n, r in enumerate(read_jsonl(DEDUP)):
        v, gen_label = votes.get(f"l:{n}", []), r["label"]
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
        if kind != "drop":
            rows.append((r, label, v, kind, gen_label))
    random.Random(0).shuffle(rows)
    out = []
    for r, label, v, kind, gen_label in rows[:CAP]:
        row = {
            "id": f"lg-{len(out) + 1:06d}", "source": "synth",
            "group": f"g-v31-26-{r['call']}-{slug(r['scenario'])}-{len(out)}",
            "prev": r["prev"], "user": r["user"], "others": r["others"], "persona": r["persona"],
            "conversation": r["conversation"], "assistant_style": r["assistant_style"],
            "scenario": r["scenario"], "trap": "long_turn", "label": label, "family": FAMILY[label],
            "votes": v, "words": len(r["user"].split()),
        }  # fmt: skip
        if kind == "relabel":
            row["label_gen"] = gen_label
        out.append(row)
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    print(dict(outcome), {"kept": len(out), "valid": len(rows)}, dict(Counter(r["label"] for r in out)))


if __name__ == "__main__":
    step = sys.argv[1]
    if step == "votes":
        rows = [{**r, "key": f"l:{n}"} for n, r in enumerate(read_jsonl(DEDUP))]
        asyncio.run(run(rows, VOTES, (1, 2, 3), True))
    else:
        {"gen": lambda: asyncio.run(gen()), "dedup": dedup, "build": build}[step]()
