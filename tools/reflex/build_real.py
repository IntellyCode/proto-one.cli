"""Labels the owner's voice turns and writes them to `<data>/reflex/real.jsonl`."""

import argparse
import asyncio
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

from tools.reflex.common import CLASSES, DEFINITIONS, ROOT, ask, json_in, reflex_dir
from tools.reflex.drafts import unfinished_drafts, utterance_conversations

SINCE = datetime(2026, 11, 26).timestamp()
TEACHER = "claude-sonnet-5-5"
BATCH_TURNS = 25
BATCH_CHARS = 14000
PARALLEL = 4


def items_from(db: sqlite3.Connection, since: float = SINCE) -> list[dict]:
    """Returns the owner's voice turns from `since`, with the line before and the reply after."""
    rows = db.execute(
        "SELECT turn_id, conversation_id, speaker, channel, t_start, text FROM turns "
        "WHERE t_start>=? AND off_record=0 ORDER BY conversation_id, t_start",
        (since,),
    ).fetchall()
    items = []
    for i, (tid, conv, spk, ch, t, text) in enumerate(rows):
        if spk != "user" or ch != "voice" or not text.strip():
            continue
        prev = next(
            (r for r in (rows[i - 1 : i] if i else []) if r[1] == conv and r[2] == "assistant"),
            None,
        )
        nxt = (
            rows[i + 1]
            if i + 1 < len(rows) and rows[i + 1][1] == conv and rows[i + 1][2] == "assistant"
            else None
        )
        items.append(
            dict(
                turn_id=tid,
                conversation_id=conv,
                t=t,
                text=text.strip(),
                prev=(prev[5][-200:] if prev else ""),
                reply=(nxt[5][:240] if nxt else ""),
            )
        )
    return items


def teacher_system() -> str:
    """Returns the system prompt that asks the teacher for one class per utterance."""
    return f"""You label what the owner said to Jarvis, his voice assistant, with the class of the short spoken sound Jarvis should make first. Utterances are speech-to-text output of the owner's voice; they may hold recognition errors.

Classes:
{DEFINITIONS}
For each utterance you see: id, the owner's words, the end of Jarvis's previous line (context), and the beginning of Jarvis's reply that followed (context; the reply can show what the owner wanted). Judge the class from the owner's words; use the context to resolve ambiguity. For a long utterance judge the speech act of the whole, usually its end. When two classes fit, pick the one whose sound still fits the other.

Answer with a JSON object only: {{"<id>": "<class>", ...}} covering every id, each class one of: {", ".join(CLASSES)}."""


def render(item: dict) -> str:
    """Returns the prompt block of one utterance with its context."""
    words = item["text"].split()
    text = (
        item["text"]
        if len(words) <= 300
        else " ".join(words[:100]) + " [...] " + " ".join(words[-200:])
    )
    return (
        f"id {item['turn_id']}\nOwner: {text}\n"
        f"Jarvis before: {item['prev']!r}\nJarvis reply: {item['reply']!r}\n"
    )


def batches_of(items: list[dict]) -> list[list[dict]]:
    """Groups the utterances into prompt batches of at most 25 items and 14000 characters."""
    batches, current, size = [], [], 0
    for item in items:
        block = render(item)
        if current and (len(current) >= BATCH_TURNS or size + len(block) > BATCH_CHARS):
            batches.append(current)
            current, size = [], 0
        current.append(item)
        size += len(block)
    batches.append(current)
    return batches


async def label(items: list[dict], system: Path) -> dict[str, str]:
    """Returns the class the teacher gives each utterance, by turn id."""
    sem = asyncio.Semaphore(PARALLEL)

    async def one(batch: list[dict]) -> dict[str, str]:
        out = await ask(system, "\n".join(render(i) for i in batch), TEACHER, "low", sem)
        try:
            return json_in(out) or {}
        except Exception:
            return {}

    labels: dict[str, str] = {}
    for result in await asyncio.gather(*(one(b) for b in batches_of(items))):
        labels.update(result)
    missing = [i for i in items if labels.get(i["turn_id"]) not in CLASSES]
    print("missing", len(missing))
    for k in range(0, len(missing), 10):
        labels.update(await one(missing[k : k + 10]))
    return labels


def split_of(conversation: str) -> str:
    """Returns `val` or `test` for a conversation, by the parity of its MD5 hash."""
    return "val" if int(hashlib.md5(conversation.encode()).hexdigest(), 16) % 2 == 0 else "test"


def rows_of(items: list[dict], labels: dict[str, str], drafts: list[tuple[str, str]]) -> list[dict]:
    """Returns the labelled turns, then the unfinished drafts as `silence_unfinished` rows."""
    out = []
    for item in items:
        label = labels.get(item["turn_id"])
        if label not in CLASSES:
            continue
        out.append(
            dict(
                text=item["text"],
                label=label,
                conversation_id=item["conversation_id"],
                turn_id=item["turn_id"],
                date=datetime.fromtimestamp(item["t"]).strftime("%Y-%m-%d"),
                words=len(item["text"].split()),
                source="turn",
                split=split_of(item["conversation_id"]),
            )
        )
    for n, (conversation, text) in enumerate(drafts):
        out.append(
            dict(
                text=text,
                label="silence_unfinished",
                conversation_id=conversation,
                turn_id=f"draft{n}",
                date="",
                words=len(text.split()),
                source="draft",
                split=split_of(conversation),
            )
        )
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    data = parser.parse_args(argv).data
    reflex = reflex_dir(data)
    reflex.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f"file:{data / 'jarvis.db'}?mode=ro", uri=True)
    items = items_from(db)
    print(len(items), "voice turns")
    system = reflex / "teacher_system.md"
    system.write_text(teacher_system())
    labels = asyncio.run(label(items, system))
    (reflex / "labels_v2.json").write_text(json.dumps(labels, indent=0))
    rows = rows_of(items, labels, unfinished_drafts(data, utterance_conversations(data)))
    with open(reflex / "real.jsonl", "w") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(Counter(row["label"] for row in rows))
    print(Counter((row["split"], row["source"]) for row in rows))


if __name__ == "__main__":
    main()
