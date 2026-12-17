"""Runs every call of the test brief manifest and appends the parsed rows to test_raw.jsonl.

Usage: python -m tools.reflex.v31_test_generate [--parallel N] [--data <data folder>]
"""

import argparse
import asyncio
import json
import random
import time
from pathlib import Path

from tools.reflex.common import BRIEFS, CLASSES, ROOT, ask, json_in, stage_prompt, v31_test_dir

TEST_BRIEFS = BRIEFS / "test"
FIELDS = ("prev", "user", "others", "scenario", "label", "trap")
GEN_MODEL = "claude-haiku-5-5"


def done_calls(raw: Path) -> set[tuple[str, int]]:
    if not raw.exists():
        return set()
    rows = (json.loads(line) for line in raw.read_text().splitlines())
    return {(row["brief"], row["call"]) for row in rows}


def valid(item: object, labels: set[str]) -> bool:
    return (
        isinstance(item, dict)
        and all(f in item for f in FIELDS)
        and isinstance(item["user"], str)
        and item["user"].strip() != ""
        and item["label"] in labels
    )


def brief_labels(entry: dict) -> set[str]:
    """Labels named in the brief's label section (lines of the form `label: ...`)."""
    text = (TEST_BRIEFS / entry["brief"]).read_text()
    return {c for c in CLASSES if f"\n{c}: " in text}


async def run_call(entry: dict, index: int, call: int, ctx: dict, sem, lock) -> None:
    rng = random.Random(500000 + index * 10000 + call)
    persona = entry["persona"][(index + call) % len(entry["persona"])]
    conversation = rng.choice(entry["conversation"])
    style = rng.choice(entry["assistant_style"])
    prompt = (
        (TEST_BRIEFS / entry["brief"]).read_text()
        .replace("<<PERSONA>>", persona)
        .replace("<<CONVERSATION>>", conversation)
        .replace("<<STYLE>>", style)
    )  # fmt: skip
    text = await ask(ctx["system"], prompt, GEN_MODEL, "low", sem)
    try:
        items = json_in(text) if text else None
    except Exception:  # noqa: BLE001
        items = None
    if not isinstance(items, list):
        msg = f"{entry['brief']} call {call}: FAIL no list"
        kept = []
    else:
        kept = [i for i in items if valid(i, ctx["labels"][entry["brief"]])]
        msg = f"{entry['brief']} call {call}: {len(items)} parsed, {len(kept)} kept"
        if not kept:
            msg += " FAIL"
    async with lock:
        if kept:
            with ctx["raw"].open("a") as fh:
                for item in kept:
                    row = {f: item[f] for f in FIELDS}
                    row.update(brief=entry["brief"], call=call, persona=persona,
                               conversation=conversation, assistant_style=style)  # fmt: skip
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        with ctx["log"].open("a") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {msg}\n")


async def run(data: Path, parallel: int) -> None:
    test = v31_test_dir(data)
    ctx = {
        "system": stage_prompt("gen_system.md", test, TEST_BRIEFS),
        "raw": test / "test_raw.jsonl", "log": test / "gen.log",
    }  # fmt: skip
    manifest = json.loads((TEST_BRIEFS / "manifest.json").read_text())
    ctx["labels"] = {entry["brief"]: brief_labels(entry) for entry in manifest}
    seen = done_calls(ctx["raw"])
    sem, lock = asyncio.Semaphore(parallel), asyncio.Lock()
    jobs = [
        run_call(entry, index, call, ctx, sem, lock)
        for index, entry in enumerate(manifest, start=1)
        for call in range(entry["calls"])
        if (entry["brief"], call) not in seen
    ]
    with ctx["log"].open("a") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')} start: {len(jobs)} calls\n")
    await asyncio.gather(*jobs)
    with ctx["log"].open("a") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')} end\n")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--parallel", type=int, default=10)
    args = parser.parse_args(argv)
    asyncio.run(run(args.data, args.parallel))


if __name__ == "__main__":
    main()
