"""Blind votes with the sharp teacher prompt on the real rows and the synthetic rows of the confused pairs.

Usage: python -m tools.reflex.v31_sharp real | synth [--data <data folder>]
`real` writes three votes per real row of a pair class to sharp_real_votes.jsonl; `synth` writes one
vote per synthetic row of a pair class to sharp_synth_votes.jsonl, then two more for each disagreement.
"""

import asyncio
import random
from pathlib import Path

from tools.reflex.common import parse_args, stage_prompt, v31_dir
from tools.reflex.v31_vote import BATCH, load, read_jsonl, vote_batch

PAIRS = [
    ("task_action", "task_lookup"), ("statement", "task_action"), ("clarify", "quick_question"),
    ("task_action", "task_delegate"), ("correction", "understood"), ("pushback", "statement"),
    ("task_action", "understood"), ("quick_question", "task_lookup"),
]  # fmt: skip
CLASSES = {c for pair in PAIRS for c in pair}


async def run(
    rows: list[dict], path: Path, system: Path, rounds: tuple[int, ...], only_disagreeing: bool
) -> None:
    sem, lock = asyncio.Semaphore(16), asyncio.Lock()
    for rnd in rounds:
        for attempt in range(4):
            have = load(path)
            todo = [
                r for r in rows
                if len(have.get(r["key"], [])) == rnd - 1
                and (rnd == 1 or not only_disagreeing or have[r["key"]][0] != r["label"])
            ]  # fmt: skip
            print(f"round {rnd} attempt {attempt}: {len(todo)} rows", flush=True)
            if not todo:
                break
            random.Random(rnd * 100 + attempt).shuffle(todo)
            await asyncio.gather(
                *(vote_batch(todo[i : i + BATCH], system, path, sem, lock) for i in range(0, len(todo), BATCH))
            )  # fmt: skip
    print("done", flush=True)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(__doc__, argv, ["real", "synth"])
    v31 = v31_dir(args.data)
    system = stage_prompt("teacher_sharp.md", v31)
    if args.step == "real":
        rows = [
            {**r, "key": f"r:{r['id']}"}
            for r in read_jsonl(v31 / "real.jsonl")
            if r["label"] in CLASSES
        ]
        asyncio.run(run(rows, v31 / "sharp_real_votes.jsonl", system, (1, 2, 3), False))
    else:
        rows = [{**r, "key": f"s:{r['id']}"} for r in read_jsonl(v31 / "synth.jsonl")
                if "stt" not in r and r["label"] in CLASSES]  # fmt: skip
        asyncio.run(run(rows, v31 / "sharp_synth_votes.jsonl", system, (1, 2, 3), True))


if __name__ == "__main__":
    main()
