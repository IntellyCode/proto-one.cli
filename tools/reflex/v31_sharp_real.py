"""Writes real_sharp.jsonl: every real row, with the sharp votes and the labels set by the boundary rules.

Usage: python -m tools.reflex.v31_sharp_real [--data <data folder>]

SET maps the last six characters of a row id to the label the boundary rules give it after the
majority of three sharp votes was read by hand against them.
"""

import json
from collections import Counter
from pathlib import Path

from tools.reflex.common import FAMILY, parse_args, v31_dir

SET = {
    "T66QZ7": "task_action", "QVQNKH": "clarify", "FQC8EB": "clarify", "6RYAVM": "task_delegate",
    "T23S8Z": "task_lookup", "THPX93": "quick_question", "P5KYKZ": "clarify", "0WYMRS": "clarify",
    "Q2CGRA": "task_action", "BCFV4G": "pushback", "MC305B": "clarify", "2MFPS1": "task_action",
    "1XH7JE": "task_lookup", "ZC6ZZC": "understood", "AEB3GT": "understood", "1XF90K": "task_lookup",
    "X5D8QZ": "clarify", "FJV33V": "task_delegate", "KK71PG": "clarify", "K8DGQR": "task_action",
    "XQMG5K": "task_action", "4RW1HM": "quick_question", "7ZQNXQ": "task_lookup",
    "7DYCC1": "quick_question", "989MHP": "clarify", "DYKQX8": "understood", "4CV4R8": "statement",
    "A669G0": "statement", "X5HY40": "task_action", "7H4AM7": "task_action"
}  # fmt: skip


def build(v31: Path) -> None:
    votes: dict[str, list[str]] = {}
    for line in (v31 / "sharp_real_votes.jsonl").read_text().splitlines():
        d = json.loads(line)
        votes.setdefault(d["key"], []).append(d["label"])
    rows = [json.loads(line) for line in (v31 / "real.jsonl").read_text().splitlines()]
    seen, changed = set(), Counter()
    for r in rows:
        v = votes.get("r:" + r["id"])
        if v:
            r["votes_sharp"] = v
        new = SET.get(r["id"][-6:])
        if new and new != r["label"]:
            seen.add(r["id"][-6:])
            changed[(r["label"], new)] += 1
            r["label_v31"], r["label"], r["family"] = r["label"], new, FAMILY[new]
    if seen != set(SET):
        raise ValueError(f"unmatched ids {set(SET) - seen}")
    (v31 / "real_sharp.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    )
    print(sum(changed.values()), changed.most_common())


def main(argv: list[str] | None = None) -> None:
    build(v31_dir(parse_args(__doc__, argv).data))


if __name__ == "__main__":
    main()
