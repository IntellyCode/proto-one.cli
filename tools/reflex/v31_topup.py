"""Generates the brief-24 top-up through Haiku and validates it with blind Sonnet votes.

Usage: python topup.py gen|votes
"""

import asyncio
import json
import random
import sys
from collections import Counter
from pathlib import Path

from tools.reflex.common import BRIEFS, ask, json_in, stage_prompt
from tools.reflex.v31_vote import BATCH, LABELS, MODEL, V3, V31, read_jsonl, show

GEN_MODEL = "claude-haiku-5-5"
FIELDS = ("prev", "user", "others", "scenario", "label", "trap")
OWN = {"silence_backchannel", "go_ahead", "statement"}
RAW = V31 / "topup_raw.jsonl"
DEDUP = V31 / "topup_dedup.jsonl"
VOTES = V31 / "topup_votes.jsonl"


def valid(item: object) -> bool:
    return (
        isinstance(item, dict)
        and all(f in item for f in FIELDS)
        and isinstance(item["user"], str)
        and item["user"].strip() != ""
        and item["label"] in OWN
    )


async def gen_call(entry: dict, call: int, system: Path, sem, lock) -> None:
    rng = random.Random(240000 + call)
    persona, conversation = rng.choice(entry["persona"]), rng.choice(entry["conversation"])
    style = rng.choice(entry["assistant_style"])
    prompt = (
        (BRIEFS / entry["brief"]).read_text()
        .replace("<<PERSONA>>", persona).replace("<<CONVERSATION>>", conversation)
        .replace("<<STYLE>>", style)
    )  # fmt: skip
    text = await ask(system, prompt, GEN_MODEL, "low", sem)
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
    entry = json.loads((BRIEFS / "manifest_v31.json").read_text())[0]
    done = {r["call"] for r in read_jsonl(RAW)} if RAW.exists() else set()
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    await asyncio.gather(
        *(gen_call(entry, c, stage_prompt("gen_system.md", V31), sem, lock) for c in range(entry["calls"]) if c not in done)
    )


def dedup() -> None:
    """Masks assistant names, drops repeats of (prev, user) and copies of the training rows.

    A row without a previous line repeats up to three times per normalised text.
    """
    from tools.reflex.validate import mask_names, norm

    seen, nulls, kept = set(), Counter(), []
    for path in (V3 / "synth.jsonl", V3 / "synth_cut.jsonl"):
        seen |= {(norm(r["prev"]), norm(r["user"])) for r in read_jsonl(path)}
    existing = len(seen)
    for row in read_jsonl(RAW):
        for field in ("prev", "user"):
            row[field], _ = mask_names(row[field], row["others"])
        key = (norm(row["prev"]), norm(row["user"]))
        if row["prev"] is None:
            nulls[key] += 1
            if nulls[key] > 3:
                continue
        elif key in seen:
            continue
        seen.add(key)
        kept.append(row)
    DEDUP.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept))
    print({"raw": len(read_jsonl(RAW)), "kept": len(kept), "existing_pairs": existing})


def load() -> dict[int, list[str]]:
    votes: dict[int, list[str]] = {}
    if VOTES.exists():
        for rec in read_jsonl(VOTES):
            votes.setdefault(rec["n"], []).append(rec["label"])
    return votes


async def vote_batch(batch, system, sem, lock) -> None:
    items = [{"i": i, "prev": show(r["prev"]), "user": show(r["user"])} for i, r in enumerate(batch)]
    text = await ask(system, json.dumps(items, ensure_ascii=False), MODEL, "low", sem)
    try:
        answer = json_in(text) if text else None
    except Exception:  # noqa: BLE001
        answer = None
    if not isinstance(answer, list):
        return
    lines = [
        json.dumps({"n": batch[o["i"]]["n"], "label": o["label"]})
        for o in answer
        if isinstance(o, dict) and isinstance(o.get("i"), int) and 0 <= o["i"] < len(batch)
        and o.get("label") in LABELS
    ]  # fmt: skip
    async with lock:
        with VOTES.open("a") as fh:
            fh.write("".join(line + "\n" for line in lines))


async def votes() -> None:
    rows = [{**r, "n": n} for n, r in enumerate(read_jsonl(DEDUP))]
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    for rnd in (1, 2, 3):
        for attempt in range(4):
            have = load()
            todo = [
                r for r in rows
                if len(have.get(r["n"], [])) == rnd - 1 and (rnd == 1 or have[r["n"]][0] != r["label"])
            ]  # fmt: skip
            print(f"round {rnd} attempt {attempt}: {len(todo)}", flush=True)
            if not todo:
                break
            random.Random(rnd * 100 + attempt).shuffle(todo)
            await asyncio.gather(
                *(vote_batch(todo[i : i + BATCH], stage_prompt("teacher_system.md", V31), sem, lock)
                  for i in range(0, len(todo), BATCH))
            )  # fmt: skip


if __name__ == "__main__":
    if sys.argv[1] == "dedup":
        dedup()
    else:
        asyncio.run({"gen": gen, "votes": votes}[sys.argv[1]]())
