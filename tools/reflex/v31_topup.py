"""Generates the brief-24 top-up through Haiku and validates it with blind Sonnet votes.

Usage: python -m tools.reflex.v31_topup gen | dedup | votes [--data <data folder>]
"""

import asyncio
import json
import random
from collections import Counter
from pathlib import Path

from tools.reflex.common import BRIEFS, ask, json_in, parse_args, stage_prompt, v3_dir, v31_dir
from tools.reflex.v31_vote import BATCH, LABELS, MODEL, read_jsonl, show

GEN_MODEL = "claude-haiku-5-5"
FIELDS = ("prev", "user", "others", "scenario", "label", "trap")
OWN = {"silence_backchannel", "go_ahead", "statement"}


def valid(item: object) -> bool:
    return (
        isinstance(item, dict)
        and all(f in item for f in FIELDS)
        and isinstance(item["user"], str)
        and item["user"].strip() != ""
        and item["label"] in OWN
    )


async def gen_call(entry: dict, call: int, system: Path, raw: Path, sem, lock) -> None:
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
        with raw.open("a") as fh:
            for item in kept:
                row = {f: item[f] for f in FIELDS}
                row.update(brief=entry["brief"], call=call, persona=persona,
                           conversation=conversation, assistant_style=style)  # fmt: skip
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"call {call}: {len(kept)} kept", flush=True)


async def gen(v31: Path) -> None:
    entry = json.loads((BRIEFS / "manifest_v31.json").read_text())[0]
    raw = v31 / "topup_raw.jsonl"
    done = {r["call"] for r in read_jsonl(raw)} if raw.exists() else set()
    system = stage_prompt("gen_system.md", v31)
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    await asyncio.gather(
        *(
            gen_call(entry, c, system, raw, sem, lock)
            for c in range(entry["calls"])
            if c not in done
        )
    )


def dedup(v3: Path, v31: Path) -> None:
    """Masks assistant names, drops repeats of (prev, user) and copies of the training rows.

    A row without a previous line repeats up to three times per normalised text.
    """
    from tools.reflex.validate import mask_names, norm

    seen, nulls, kept = set(), Counter(), []
    for path in (v3 / "synth.jsonl", v3 / "synth_cut.jsonl"):
        seen |= {(norm(r["prev"]), norm(r["user"])) for r in read_jsonl(path)}
    existing = len(seen)
    raw = read_jsonl(v31 / "topup_raw.jsonl")
    for row in raw:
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
    (v31 / "topup_dedup.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept)
    )
    print({"raw": len(raw), "kept": len(kept), "existing_pairs": existing})


def load(path: Path) -> dict[int, list[str]]:
    votes: dict[int, list[str]] = {}
    if path.exists():
        for rec in read_jsonl(path):
            votes.setdefault(rec["n"], []).append(rec["label"])
    return votes


async def vote_batch(batch, system, path: Path, sem, lock) -> None:
    items = [
        {"i": i, "prev": show(r["prev"]), "user": show(r["user"])} for i, r in enumerate(batch)
    ]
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
        with path.open("a") as fh:
            fh.write("".join(line + "\n" for line in lines))


async def votes(v31: Path) -> None:
    rows = [{**r, "n": n} for n, r in enumerate(read_jsonl(v31 / "topup_dedup.jsonl"))]
    path = v31 / "topup_votes.jsonl"
    system = stage_prompt("teacher_system.md", v31)
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    for rnd in (1, 2, 3):
        for attempt in range(4):
            have = load(path)
            todo = [
                r for r in rows
                if len(have.get(r["n"], [])) == rnd - 1 and (rnd == 1 or have[r["n"]][0] != r["label"])
            ]  # fmt: skip
            print(f"round {rnd} attempt {attempt}: {len(todo)}", flush=True)
            if not todo:
                break
            random.Random(rnd * 100 + attempt).shuffle(todo)
            await asyncio.gather(
                *(vote_batch(todo[i : i + BATCH], system, path, sem, lock)
                  for i in range(0, len(todo), BATCH))
            )  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    args = parse_args(__doc__, argv, ["gen", "dedup", "votes"])
    v31 = v31_dir(args.data)
    if args.step == "dedup":
        dedup(v3_dir(args.data), v31)
    else:
        asyncio.run({"gen": gen, "votes": votes}[args.step](v31))


if __name__ == "__main__":
    main()
