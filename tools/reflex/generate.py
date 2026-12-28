"""Runs every call of the brief manifest through Haiku and appends the rows to `synth_raw.jsonl`.

The calls already in `<data>/reflex/v3/synth_raw.jsonl` are skipped, so a rerun resumes.
"""

import argparse
import asyncio
import json
import random
import time
from pathlib import Path

from tools.reflex.common import BRIEFS, CLASSES, ROOT, ask, json_in, stage_prompt, v3_dir

MODEL = "claude-haiku-5-5"
FIELDS = ("prev", "user", "others", "scenario", "label", "trap")


def done_calls(raw: Path) -> set[tuple[str, int]]:
    """Returns the (brief, call) pairs `raw` holds."""
    if not raw.exists():
        return set()
    rows = [json.loads(line) for line in raw.read_text().splitlines()]
    return {(row["brief"], row["call"]) for row in rows}


def valid(item: object, labels: set[str]) -> bool:
    """Returns whether `item` is a row with every field, a spoken text and a known label."""
    return (
        isinstance(item, dict)
        and all(f in item for f in FIELDS)
        and isinstance(item["user"], str)
        and item["user"].strip() != ""
        and item["label"] in labels
    )


def brief_labels(brief: str) -> set[str]:
    """Returns the classes the brief defines (lines of the form `<class>: ...`)."""
    text = (BRIEFS / brief).read_text()
    return {c for c in CLASSES if f"\n{c}: " in text}


async def run_call(entry: dict, index: int, call: int, system: Path, v3: Path, sem, lock) -> None:
    rng = random.Random(index * 10000 + call)
    persona = rng.choice(entry["persona"])
    conversation = rng.choice(entry["conversation"])
    style = rng.choice(entry["assistant_style"])
    prompt = (
        (BRIEFS / entry["brief"])
        .read_text()
        .replace("<<PERSONA>>", persona)
        .replace("<<CONVERSATION>>", conversation)
        .replace("<<STYLE>>", style)
    )
    text = await ask(system, prompt, MODEL, "low", sem)
    try:
        items = json_in(text) if text else None
    except Exception:  # noqa: BLE001
        items = None
    if not isinstance(items, list):
        msg = f"{entry['brief']} call {call}: FAIL no list"
        kept = []
    else:
        labels = brief_labels(entry["brief"])
        kept = [i for i in items if valid(i, labels)]
        msg = f"{entry['brief']} call {call}: {len(items)} parsed, {len(kept)} kept"
        if not kept:
            msg += " FAIL"
    async with lock:
        if kept:
            with (v3 / "synth_raw.jsonl").open("a") as fh:
                for item in kept:
                    row = {f: item[f] for f in FIELDS}
                    row.update(
                        brief=entry["brief"],
                        call=call,
                        persona=persona,
                        conversation=conversation,
                        assistant_style=style,
                    )
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        with (v3 / "gen.log").open("a") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {msg}\n")


async def run(data: Path, parallel: int) -> None:
    v3 = v3_dir(data)
    system = stage_prompt("gen_system.md", v3)
    manifest = json.loads((BRIEFS / "manifest.json").read_text())
    seen = done_calls(v3 / "synth_raw.jsonl")
    sem, lock = asyncio.Semaphore(parallel), asyncio.Lock()
    jobs = [
        run_call(entry, index, call, system, v3, sem, lock)
        for index, entry in enumerate(manifest, start=1)
        for call in range(entry["calls"])
        if (entry["brief"], call) not in seen
    ]
    with (v3 / "gen.log").open("a") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')} start: {len(jobs)} calls\n")
    await asyncio.gather(*jobs)
    with (v3 / "gen.log").open("a") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')} end\n")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--parallel", type=int, default=10)
    args = parser.parse_args(argv)
    asyncio.run(run(args.data, args.parallel))


if __name__ == "__main__":
    main()
