"""Writes `<data>/reflex/v3/synth_cut.jsonl`: one programmatic unfinished prefix per long row.

A speaking row of `synth.jsonl` with at least 12 words and no STT variant yields a prefix that ends
on a function word with two or more words left in its sentence; the row is labelled
`silence_unfinished`. Training reads `synth.jsonl` together with `synth_cut.jsonl`.
"""

import argparse
import json
import random
from pathlib import Path

from tools.reflex.common import ROOT, SILENT, v3_dir

FUNCTION_WORDS = set(
    "and but so because or if that which then with to of for in on at the a an my your his her our "
    "their i we you it is was be about like what how when where who".split()
)
CUT_MIN_WORDS = 12
CUT_RANGE = (0.4, 0.9)
CUT_MIN_PREFIX = 3


def _word(token: str) -> str:
    return token.strip(".,;:!?\"'()-").lower()


def cut_prefix(user: str, rng: random.Random) -> str | None:
    """Returns a prefix of `user` ending on a function word, or None when no cut fits."""
    words = user.split()
    n = len(words)
    if n < CUT_MIN_WORDS:
        return None
    sentence_end = [i for i, w in enumerate(words) if w[-1] in ".!?"] + [n - 1]
    left = [min(e for e in sentence_end if e >= i) - i for i in range(n)]
    start = int(rng.uniform(*CUT_RANGE) * n)
    for last in range(min(start, n) - 1, CUT_MIN_PREFIX - 2, -1):
        if (
            _word(words[last]) in FUNCTION_WORDS
            and words[last][-1] not in ".!?"
            and left[last] >= 2
        ):
            return " ".join(words[: last + 1]).rstrip(".,;:!?-\"' ")
    return None


def cut_rows(rows: list[dict]) -> list[dict]:
    """Returns the unfinished-prefix rows of the long speaking rows."""
    cut = []
    for row in rows:
        if "stt" in row or row["label"] in SILENT or row["words"] < CUT_MIN_WORDS:
            continue
        prefix = cut_prefix(row["user"], random.Random(row["id"]))
        if prefix:
            cut.append(
                {
                    **row,
                    "id": f"cut-{row['id']}",
                    "user": prefix,
                    "words": len(prefix.split()),
                    "label": "silence_unfinished",
                    "family": "silence",
                }
            )
    return cut


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    v3 = v3_dir(parser.parse_args(argv).data)
    rows = [json.loads(line) for line in (v3 / "synth.jsonl").read_text().splitlines()]
    cut = cut_rows(rows)
    (v3 / "synth_cut.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cut)
    )
    print(len(cut), "cut rows of", len(rows))


if __name__ == "__main__":
    main()
