"""Writes synthetic utterances to `<data>/reflex/synthetic.jsonl`, one query per class."""

import argparse
import asyncio
import json
import random
from collections import Counter
from pathlib import Path

from tools.reflex.common import CLASSES, ROOT, ask, json_in, reflex_dir
from tools.reflex.gen_synth_lib import PERSONAS, SYSTEM, TOPICS, prompt

MODEL = "claude-haiku-5-5"
PER_QUERY = 28
PARALLEL = 6
SEED = 11


def merge(results: list[list[dict]]) -> list[dict]:
    """Returns the utterances of every result with each text once, letter case aside, in order."""
    seen, out = set(), []
    for rows in results:
        for row in rows:
            key = row["text"].lower()
            if key not in seen:
                seen.add(key)
                out.append(row)
    return out


async def generate(reflex: Path) -> list[dict]:
    """Queries every persona and class once, and returns the merged utterances."""
    system = reflex / "synth_system.md"
    system.parent.mkdir(parents=True, exist_ok=True)
    system.write_text(SYSTEM)
    rng = random.Random(SEED)
    sem = asyncio.Semaphore(PARALLEL)

    async def one(persona: str, cls: str) -> list[dict]:
        topics = rng.sample(TOPICS, 4)
        out = await ask(system, prompt(persona, cls, PER_QUERY, topics), MODEL, "low", sem)
        try:
            items = [s for s in json_in(out) if isinstance(s, str) and s.strip()]
        except Exception:
            items = []
        print(persona, cls, len(items), flush=True)
        return [
            dict(text=s.strip(), label=cls, persona=persona, words=len(s.split())) for s in items
        ]

    results = await asyncio.gather(*(one(p, c) for p in PERSONAS for c in CLASSES))
    return merge(results)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    reflex = reflex_dir(parser.parse_args(argv).data)
    rows = asyncio.run(generate(reflex))
    with open(reflex / "synthetic.jsonl", "w") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(len(rows), sorted(Counter(row["label"] for row in rows).items()))


if __name__ == "__main__":
    main()
