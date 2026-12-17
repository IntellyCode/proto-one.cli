"""Writes synth_sharp.jsonl: all synthetic rows, relabelled where the sharp votes decide.

A clean row changes label when its first sharp vote differs, three votes were cast and all three
agree on a label that forms one of the eight pairs with the generator label. STT rows take the
label of their clean source row.
"""

import json
from collections import Counter

from tools.reflex.common import FAMILY
from tools.reflex.v31_build import stt_sources
from tools.reflex.v31_sharp import PAIRS
from tools.reflex.v31_vote import V31, load, read_jsonl

FAMILY["silence_backchannel"] = "silence"
PAIR_SET = {frozenset(p) for p in PAIRS}


def main() -> None:
    votes = load(V31 / "sharp_synth_votes.jsonl")
    rows = read_jsonl(V31 / "synth.jsonl")
    by_id = {r["id"]: r for r in rows}
    changed, outside, kinds = Counter(), Counter(), Counter()
    for r in rows:
        v = votes.get(f"s:{r['id']}")
        if not v or "stt" in r:
            continue
        r["votes_sharp"] = v
        kinds["agree_first" if v[0] == r["label"] else "disagree_first"] += 1
        if v[0] == r["label"] or len(v) < 3 or len(set(v)) != 1:
            continue
        if frozenset((r["label"], v[0])) not in PAIR_SET:
            outside[(r["label"], v[0])] += 1
            continue
        changed[(r["label"], v[0])] += 1
        r["label_v31"], r["label"], r["family"] = r["label"], v[0], FAMILY[v[0]]
    stt_changed = Counter()
    stt_rows = [r for r in rows if "stt" in r]
    if stt_rows:
        src = stt_sources([r for r in read_jsonl(V31.parent / "v3" / "synth.jsonl")])
        for r in stt_rows:
            s = by_id[src[r["id"]]]
            if "label_v31" in s:
                r["label_v31"], r["label"], r["family"] = r["label"], s["label"], s["family"]
                stt_changed[(r["label_v31"], r["label"])] += 1
    (V31 / "synth_sharp.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(dict(kinds), "changed", sum(changed.values()), changed.most_common())
    print("stt", sum(stt_changed.values()), "outside pairs", sum(outside.values()), outside.most_common(8))


if __name__ == "__main__":
    main()
