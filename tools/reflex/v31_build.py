"""Builds v31 synth.jsonl, synth_cut.jsonl and real.jsonl from the v3 rows, the votes and the top-up.

Usage: python -m tools.reflex.v31_build [--data <data folder>]
"""

import json
import random
import shutil
from collections import Counter
from pathlib import Path

from tools.reflex.common import FAMILY, parse_args, v3_dir, v31_dir
from tools.reflex.v31_vote import load, read_jsonl
from tools.reflex.validate import slug, stt_variants

REAL_KEEP = {
    "NZHE94", "VRV920", "WXHSTT", "6YZ11B", "JAT1X0", "BCJ0A2", "MQ62TN", "6VCRYN", "8RMPSJ",
    "28JEDG", "AYHPR4", "H1PP3F", "16DP3H", "QGGZ35", "A669G0", "4DPYGW", "JRKQZ3", "W91NAB",
    "R4X8FB", "QHN8PC",
}  # fmt: skip
REAL_SET = {"1C3A9R": "silence_backchannel"}


def majority(votes: list[str], old: str) -> str:
    label, n = Counter(votes).most_common(1)[0]
    return label if n >= 2 else old


def write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def relabel(row: dict, new: str, votes: list[str]) -> None:
    row["votes_v31"] = votes
    if new != row["label"]:
        row["label_v3"], row["label"], row["family"] = row["label"], new, FAMILY[new]


def stt_sources(rows: list[dict]) -> dict[str, str]:
    """Maps every STT row id to its clean source id by replaying the v3 build's random draws."""
    clean = [r for r in rows if "stt" not in r]
    stt = [r for r in rows if "stt" in r]
    rng, pairs, k = random.Random(7), {}, 0
    for r in clean:
        if r["label"] == "silence_unfinished" or rng.random() >= 0.15:
            continue
        variant = stt_variants(r["user"], rng)
        if variant:
            if stt[k]["user"] != variant[1] or stt[k]["group"] != r["group"]:
                raise ValueError(f"replay diverges at {stt[k]['id']}")
            pairs[stt[k]["id"]] = r["id"]
            k += 1
    if k != len(stt):
        raise ValueError("replay count differs")
    return pairs


def build(v3: Path, v31: Path) -> None:
    votes = load(v31 / "votes.jsonl")
    synth = read_jsonl(v3 / "synth.jsonl")
    sources = stt_sources(synth)
    by_id = {r["id"]: r for r in synth}
    stats = {"synth": Counter(), "real": Counter(), "stt": Counter()}
    for r in synth:
        if "stt" in r:
            continue
        v = votes.get(f"s:{r['id']}")
        if v:
            relabel(r, majority(v, r["label"]), v)
            if "label_v3" in r:
                stats["synth"][(r["label_v3"], r["label"])] += 1
    for r in synth:
        if "stt" in r:
            src = by_id[sources[r["id"]]]
            if "label_v3" in src:
                r["label_v3"], r["label"], r["family"] = r["label"], src["label"], src["family"]
                stats["stt"][(r["label_v3"], r["label"])] += 1

    real = read_jsonl(v3 / "real.jsonl")
    hand = Counter()
    for r in real:
        v = votes.get(f"r:{r['id']}")
        if not v:
            continue
        new = majority(v, r["label"])
        tail = r["id"][-6:]
        if new != r["label"]:
            hand["read"] += 1
            if tail in REAL_KEEP:
                new = r["label"]
                hand["kept"] += 1
            elif tail in REAL_SET:
                new = REAL_SET[tail]
                hand["set_by_hand"] += 1
        relabel(r, new, v)
        if "label_v3" in r:
            stats["real"][(r["label_v3"], r["label"])] += 1

    top = read_jsonl(v31 / "topup_dedup.jsonl")
    tvotes: dict[int, list[str]] = {}
    for rec in read_jsonl(v31 / "topup_votes.jsonl"):
        tvotes.setdefault(rec["n"], []).append(rec["label"])
    count = max(int(r["id"].split("-")[1]) for r in synth)
    outcome, new_rows = Counter(), []
    for n, r in enumerate(top):
        v, gen = tvotes.get(n, []), r["label"]
        if not v:
            outcome["unvoted"] += 1
            continue
        if v[0] == gen:
            kind, label = "first", gen
        elif len(v) == 3 and v.count(gen) >= 2:
            kind, label = "two_of_three", gen
        elif len(v) == 3 and len(set(v)) == 1:
            kind, label = "relabel", v[0]
        else:
            kind, label = "drop", gen
        outcome[kind] += 1
        if kind == "drop":
            continue
        count += 1
        row = {
            "id": f"s-{count:06d}", "source": "synth",
            "group": f"g-v3-24-{r['call']}-{slug(r['scenario'])}",
            "prev": r["prev"], "user": r["user"], "others": r["others"], "persona": r["persona"],
            "conversation": r["conversation"], "assistant_style": r["assistant_style"],
            "scenario": r["scenario"], "trap": None if r["trap"] in (None, "null") else r["trap"],
            "label": label, "family": FAMILY[label], "votes": v, "words": len(r["user"].split()),
        }  # fmt: skip
        if kind == "relabel":
            row["label_gen"] = gen
        new_rows.append(row)
    write(v31 / "synth.jsonl", synth + new_rows)
    write(v31 / "real.jsonl", real)
    shutil.copy(v3 / "synth_cut.jsonl", v31 / "synth_cut.jsonl")
    summary = {
        "voted_synth": sum(1 for k in votes if k.startswith("s:")),
        "voted_real": sum(1 for k in votes if k.startswith("r:")),
        "synth_changed": sum(stats["synth"].values()),
        "stt_changed": sum(stats["stt"].values()),
        "real_changed": sum(stats["real"].values()),
        "real_hand": dict(hand),
        "synth_pairs": [[list(k), v] for k, v in stats["synth"].most_common()],
        "stt_pairs": [[list(k), v] for k, v in stats["stt"].most_common()],
        "real_pairs": [[list(k), v] for k, v in stats["real"].most_common()],
        "topup_raw": len(top),
        "topup_outcome": dict(outcome),
        "topup_kept": len(new_rows),
        "topup_labels": dict(Counter(r["label"] for r in new_rows)),
        "final_synth_clean": dict(Counter(r["label"] for r in synth + new_rows if "stt" not in r)),
        "final_synth_stt": dict(Counter(r["label"] for r in synth if "stt" in r)),
        "final_real": dict(Counter(r["label"] for r in real)),
    }
    (v31 / "build_summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps({k: v for k, v in summary.items() if not k.endswith("pairs")}))


def main(argv: list[str] | None = None) -> None:
    args = parse_args(__doc__, argv)
    build(v3_dir(args.data), v31_dir(args.data))


if __name__ == "__main__":
    main()
