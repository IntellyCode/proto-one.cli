"""Votes three blind Sonnet rounds on the relabel selection and writes votes.jsonl.

Usage: python -m tools.reflex.v31_vote [--data <data folder>]
"""

import asyncio
import json
import random
from pathlib import Path

from tools.reflex.common import CLASSES, ask, json_in, parse_args, stage_prompt, v3_dir, v31_dir

LABELS = set(CLASSES)
BATCH, MODEL = 40, "claude-sonnet-5-5"
A = {"backchannel", "answer_not_approval", "thanks_wrapper"}
B = {"statement", "go_ahead", "understood", "thanks", "stop_enough", "praise"}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def show(text: str | None) -> str | None:
    return None if text is None else text.replace("{A}", "Jarvis").replace("{U}", "sir")


def selection(v3: Path) -> list[dict]:
    """Returns the rows to vote on; each carries `key` (a file prefix and the row id)."""
    rows = []
    for r in read_jsonl(v3 / "synth.jsonl"):
        if "stt" in r:
            continue
        if r["trap"] in A or (r["words"] <= 4 and r["label"] in B):
            rows.append({**r, "key": f"s:{r['id']}"})
    for r in read_jsonl(v3 / "real.jsonl"):
        if 1 <= r["words"] <= 6:
            rows.append({**r, "key": f"r:{r['id']}"})
    return rows


def load(path: Path) -> dict[str, list[str]]:
    votes: dict[str, list[str]] = {}
    if path.exists():
        for rec in read_jsonl(path):
            votes.setdefault(rec["key"], []).append(rec["label"])
    return votes


async def vote_batch(batch, system, path, sem, lock) -> None:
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
        json.dumps({"key": batch[o["i"]]["key"], "label": o["label"]})
        for o in answer
        if isinstance(o, dict)
        and isinstance(o.get("i"), int)
        and 0 <= o["i"] < len(batch)
        and o.get("label") in LABELS
    ]
    async with lock:
        with path.open("a") as fh:
            fh.write("".join(line + "\n" for line in lines))


async def run(v3: Path, v31: Path) -> None:
    rows = selection(v3)
    system = stage_prompt("teacher_system.md", v31)
    path = v31 / "votes.jsonl"
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    for rnd in (1, 2, 3):
        for attempt in range(4):
            have = load(path)
            todo = [r for r in rows if len(have.get(r["key"], [])) == rnd - 1]
            print(f"round {rnd} attempt {attempt}: {len(todo)} rows", flush=True)
            if not todo:
                break
            random.Random(rnd * 100 + attempt).shuffle(todo)
            await asyncio.gather(
                *(
                    vote_batch(todo[i : i + BATCH], system, path, sem, lock)
                    for i in range(0, len(todo), BATCH)
                )
            )
    print("done", flush=True)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(__doc__, argv)
    asyncio.run(run(v3_dir(args.data), v31_dir(args.data)))


if __name__ == "__main__":
    main()
