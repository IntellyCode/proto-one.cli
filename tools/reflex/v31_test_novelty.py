"""Novelty gate of the test set: exact matches, Gemma cosine cut, blind judge.

Usage: python -m tools.reflex.v31_test_novelty exact | embed | cut | judge [--data <data folder>]
"""

import asyncio
import json
import random
from collections import Counter
from pathlib import Path

import numpy as np

from tools.reflex.common import (
    BRIEFS,
    ask,
    json_in,
    parse_args,
    stage_prompt,
    v31_dir,
    v31_test_dir,
)
from tools.reflex.validate import norm, read_jsonl

THRESHOLD = 0.95
MIN_WORDS = 4
JUDGE_ROWS = 300
JUDGE_MODEL = "claude-opus-5-5"


def render(text: str) -> str:
    return text.replace("{A}", "Jarvis").replace("{U}", "sir")


def train_rows(v31: Path) -> list[dict]:
    return [r for name in ("synth.jsonl", "synth_cut.jsonl") for r in read_jsonl(v31 / name)]


def train_users(v31: Path) -> list[str]:
    return sorted({render(r["user"]) for r in train_rows(v31)})


def exact(v31: Path, test: Path) -> None:
    train = {norm(u) for u in train_users(v31) if len(norm(u).split()) >= MIN_WORDS}
    rows, kept = read_jsonl(test / "test_valid.jsonl"), []
    for r in rows:
        key = norm(render(r["user"]))
        if len(key.split()) >= MIN_WORDS and key in train:
            continue
        kept.append(r)
    (test / "test_exact.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept)
    )
    stats = json.loads((test / "stats.json").read_text())
    stats["novelty_exact"] = {"in": len(rows), "dropped": len(rows) - len(kept), "kept": len(kept)}
    (test / "stats.json").write_text(json.dumps(stats, indent=1))
    print(stats["novelty_exact"])


def embed_texts(texts: list[str], models: Path, batch: int = 32) -> np.ndarray:
    from jarvis.memory.embedder import CLASSIFICATION, EMBED_MODEL, Embedder

    embedder = Embedder(EMBED_MODEL, models)
    order = np.argsort([len(t) for t in texts])
    out = np.zeros((len(texts), 768), dtype=np.float32)
    for start in range(0, len(texts), batch):
        idx = order[start : start + batch]
        out[idx] = embedder.embed_texts([CLASSIFICATION + texts[i] for i in idx])
        if start % (batch * 100) == 0:
            print(f"embedded {start}/{len(texts)}", flush=True)
    return out


def embed(v31: Path, test: Path, models: Path) -> None:
    users = train_users(v31)
    print(f"{len(users)} unique training users", flush=True)
    vectors = embed_texts(users, models)
    np.savez(test / "novelty_emb.npz", users=np.array(users), vectors=vectors.astype(np.float16))
    print("saved", test / "novelty_emb.npz")


def neighbours(
    rows: list[dict], test: Path, models: Path
) -> tuple[np.ndarray, np.ndarray, list[str]]:
    cache = np.load(test / "novelty_emb.npz")
    users, train = list(cache["users"]), cache["vectors"].astype(np.float32)
    vectors = embed_texts([render(r["user"]) for r in rows], models)
    sims = vectors @ train.T
    top = np.argsort(-sims, axis=1)[:, :5]
    return np.take_along_axis(sims, top, axis=1), top, users


def cut(v31: Path, test: Path, models: Path) -> None:
    rows = read_jsonl(test / "test_exact.jsonl")
    sims, top, _ = neighbours(rows, test, models)
    np.savez(test / "novelty_top.npz", sims=sims, top=top)
    best = sims[:, 0]
    kept, per_brief, dropped = [], {}, Counter()
    for r, s in zip(rows, best, strict=True):
        long = len(r["user"].split()) >= MIN_WORDS
        r["novelty_cos"] = round(float(s), 4)
        per_brief.setdefault(r["brief"][:2], []).append((float(s), long))
        if long and s > THRESHOLD:
            dropped[r["brief"][:2]] += 1
            continue
        kept.append(r)
    (test / "test_novel.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept)
    )
    table = {}
    for b, vals in sorted(per_brief.items()):
        long = np.array([s for s, is_long in vals if is_long])
        table[b] = {
            "rows": len(vals),
            "long": len(long),
            "median": round(float(np.median(long)), 3) if len(long) else None,
            "p95": round(float(np.percentile(long, 95)), 3) if len(long) else None,
            "max": round(float(long.max()), 3) if len(long) else None,
            "dropped": dropped[b],
        }
    stats = json.loads((test / "stats.json").read_text())
    stats["novelty_cos"] = {
        "in": len(rows),
        "dropped": len(rows) - len(kept),
        "kept": len(kept),
        "per_brief": table,
        "short_rows_median": round(
            float(
                np.median(
                    [
                        s
                        for r, s in zip(rows, best, strict=True)
                        if len(r["user"].split()) < MIN_WORDS
                    ]
                )
            ),
            3,
        ),
    }
    (test / "stats.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps({k: v for k, v in stats["novelty_cos"].items() if k != "per_brief"}))


def line(r: dict) -> dict:
    return {"prev": render(r["prev"]) if r["prev"] else None, "user": render(r["user"])}


async def judge(v31: Path, test: Path, models: Path) -> None:
    rows = read_jsonl(test / "test_novel.jsonl")
    pick = sorted(random.Random(11).sample(range(len(rows)), JUDGE_ROWS))
    _, top, _ = neighbours([rows[i] for i in pick], test, models)
    system = stage_prompt("judge_system.md", test, BRIEFS / "test")
    train = {}
    for r in train_rows(v31):
        train.setdefault(render(r["user"]), r)
    users = sorted(train)
    items = []
    for k, i in enumerate(pick):
        items.append(
            {
                "i": k,
                "test_row": line(rows[i]),
                "training_rows": [line(train[users[j]]) for j in top[k]],
            }
        )
    sem = asyncio.Semaphore(10)
    batches = [items[i : i + 10] for i in range(0, len(items), 10)]

    async def one(batch):
        text = await ask(system, json.dumps(batch, ensure_ascii=False), JUDGE_MODEL, "low", sem)
        try:
            return json_in(text)
        except Exception:  # noqa: BLE001
            return []

    results = await asyncio.gather(*(one(b) for b in batches))
    out = []
    for answer in results:
        for obj in answer:
            if isinstance(obj, dict) and isinstance(obj.get("i"), int):
                k = obj["i"]
                out.append(
                    {
                        **obj,
                        "n": rows[pick[k]]["n"],
                        "id_pick": pick[k],
                        "test_row": items[k]["test_row"],
                        "brief": rows[pick[k]]["brief"],
                        "label": rows[pick[k]]["label"],
                        "cos": rows[pick[k]]["novelty_cos"],
                    }
                )
    (test / "judge.jsonl").write_text(
        "".join(json.dumps(o, ensure_ascii=False) + "\n" for o in out)
    )
    same = sum(1 for o in out if o.get("same_dataset") is True)
    para = sum(1 for o in out if o.get("paraphrase") is True)
    print({"judged": len(out), "same_dataset": same, "paraphrase": para})
    stats = json.loads((test / "stats.json").read_text())
    stats["judge"] = {
        "judged": len(out),
        "same_dataset": same,
        "paraphrase": para,
        "same_rate": round(same / max(len(out), 1), 3),
        "paraphrase_rate": round(para / max(len(out), 1), 3),
    }
    (test / "stats.json").write_text(json.dumps(stats, indent=1))


def main(argv: list[str] | None = None) -> None:
    args = parse_args(__doc__, argv, ["exact", "embed", "cut", "judge"])
    v31, test, models = v31_dir(args.data), v31_test_dir(args.data), args.data.parent / "models"
    if args.step == "judge":
        asyncio.run(judge(v31, test, models))
    elif args.step == "exact":
        exact(v31, test)
    elif args.step == "embed":
        embed(v31, test, models)
    else:
        cut(v31, test, models)


if __name__ == "__main__":
    main()
