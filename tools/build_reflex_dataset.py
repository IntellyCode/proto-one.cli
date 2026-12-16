"""Builds the reflex's real-turn dataset under `<data>/reflex/` from the owner's turns.

The script reads `<data>/jarvis.db` and `<data>/logs/debug*.log` read-only, and writes:

- `real.jsonl`: one row per owner turn since 2026-11-26 that is not off the record, and one row per
  draft a pause read that the same utterance later extended (a draft ends without a sentence
  mark). A row holds `id` (the turn id, or `draft:<utterance>:<n>`), `kind` (`turn` or `draft`),
  `conversation`, `date` (ISO, null for a draft), `text`, `words` (whitespace-separated count),
  `round1` (the first-sentence class of the answer that followed, the round-1 teacher label) and
  `judged` (the class the round-1 reflex logged for the utterance, null when none was logged).
- `real_val.jsonl` and `real_test.jsonl`: the rows of `real.jsonl` split by conversation. A
  conversation whose SHA-256 digest is even goes to `real_val`, an odd one to `real_test`, so
  every run assigns a conversation to the same split and a new turn joins its conversation's split.

The v2 class of each turn comes from a labels file read by tools/train_reflex.py; the drafts are
`silence_unfinished` there. Owner text stays under `<data>` and is never written to the repository.

Run: uv run python tools/build_reflex_dataset.py [--data <data folder>]
"""

import argparse
import ast
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SINCE = datetime(2026, 11, 26).timestamp()
SILENCE = "silence"
RULES = [
    ("greeting", r"^(good (morning|afternoon|evening)|hi|hello|hey|welcome back|morning"
     r"|evening)\b"),
    ("farewell", r"^(good night|goodnight|bye|goodbye|see you|sleep well|take care)\b"),
    ("thanks_received", r"^(you're welcome|you are welcome|any ?time|happy to|my pleasure|glad to"
     r"|pleasure|no problem|gladly|always a pleasure)\b"),
    ("presence", r"^(here\b|yes, i'm here|i'm here|i hear|i can hear|yes, i hear|yes, loud"
     r"|go ahead|i'm listening|listening|ready\b|yes, here|yes, i can hear|yes, you're clear"
     r"|loud and clear|yes, ready)"),
    ("thinking", r"^(hm+|let me (think|see|look|check|find|read|pull|try|trace|get|run|open|go"
     r"|take|work)|one moment|one sec|just a moment|give me|let's see|good question"
     r"|interesting|well\b)"),
    ("task_ack", r"^(on it|will do|of course|sure|okay|ok|alright|right away|certainly"
     r"|absolutely|consider it|got it|noted|roger)\b"),
    ("understood", r"^(understood|i understand|i see|i'll (hold|keep|remember|note|treat|take))\b"),
    ("task_ack", r"^(checking|muting|playing|opening|reloading|reading|searching|looking|setting"
     r"|starting|stopping|writing|sending|pausing|launching|pulling|running|listing|saving|adding"
     r"|reminding|turning|switching|taking|drafting|updating|fetching|loading|finding|calling"
     r"|creating|closing|resuming|skipping|unmuting|waking|rewinding|asking|fixing|testing"
     r"|scheduling|deleting|removing)\b"),
    ("task_ack", r"^(done|saved|stopped|reloaded|sent|muted|paused|played|opened|set|added"
     r"|started|created|deleted|removed|finished|all set|it's done|updated|written)\b"),
    ("task_ack", r"^(trying (it )?again|trying the|one more try)\b"),
]  # fmt: skip
FIRST_SENTENCE = re.compile(r"^(.{1,160}?[.?!…:])(\s|$)", re.S)
TRANSCRIPT = re.compile(r"Transcript read: utt=(\S+) words=\d+ at=\S+ text=(.*)$")
JUDGEMENT = re.compile(r"Reflex: utt=(\S+) text=.*? class=(\S+) p=")


def first_sentence(text: str) -> str:
    """The text up to its first sentence mark, at most 160 characters."""
    text = text.strip()
    found = FIRST_SENTENCE.match(text)
    return found.group(1) if found else text[:160]


def opener_label(opener: str, owner: str) -> str:
    """The round-1 class of an assistant turn's first sentence, given what the owner said."""
    head = re.sub(r"[.,!?…:;]+$", "", opener.lower().lstrip(' "“'))
    for label, pattern in RULES:
        if re.match(pattern, head):
            if label == "farewell":
                return "good_night" if "night" in owner.lower() else "goodbye"
            return label
    return SILENCE


def judgements(data: Path) -> dict[str, str]:
    """The class the round-1 reflex logged for each utterance id, from the DEBUG lines."""
    logged: dict[str, str] = {}
    for log in sorted((data / "logs").glob("debug*.log")):
        for line in log.read_text(errors="replace").splitlines():
            found = JUDGEMENT.search(line)
            if found is not None:
                logged[found.group(1)] = found.group(2)
    return logged


def owner_rows(data: Path, logged: dict[str, str]) -> list[dict]:
    """The owner's turns since `SINCE` that are not off the record, read-only."""
    database = sqlite3.connect(f"file:{data / 'jarvis.db'}?mode=ro", uri=True)
    rows = database.execute(
        "SELECT turn_id, conversation_id, speaker, text, t_start, utterance_id FROM turns "
        "WHERE t_start >= ? AND off_record = 0 ORDER BY conversation_id, t_start",
        (SINCE,),
    ).fetchall()
    database.close()
    records = []
    for index, (turn_id, conversation, speaker, text, t_start, utterance) in enumerate(rows):
        if speaker != "user" or not text.strip():
            continue
        following = rows[index + 1] if index + 1 < len(rows) else None
        answered = (
            following is not None and following[1] == conversation and following[2] == "assistant"
        )
        round1 = opener_label(first_sentence(following[3]), text) if answered else SILENCE
        records.append({
            "id": turn_id,
            "kind": "turn",
            "conversation": conversation,
            "date": datetime.fromtimestamp(t_start).date().isoformat(),
            "text": text.strip(),
            "words": len(text.split()),
            "round1": round1,
            "judged": logged.get(utterance),
        })  # fmt: skip
    return records


def draft_rows(data: Path) -> list[dict]:
    """The drafts a pause read that the same utterance later extended, read from the logs."""
    database = sqlite3.connect(f"file:{data / 'jarvis.db'}?mode=ro", uri=True)
    rows = database.execute(
        "SELECT utterance_id, conversation_id FROM turns WHERE utterance_id IS NOT NULL"
    ).fetchall()
    database.close()
    conversations = dict(rows)
    reads: dict[str, list[str]] = defaultdict(list)
    for log in sorted((data / "logs").glob("debug*.log")):
        for line in log.read_text(errors="replace").splitlines():
            found = TRANSCRIPT.search(line)
            if found is None:
                continue
            text = ast.literal_eval(found.group(2)).strip()
            if text and (not reads[found.group(1)] or reads[found.group(1)][-1] != text):
                reads[found.group(1)].append(text)
    records = []
    for utterance, texts in reads.items():
        drafts = [
            earlier
            for earlier, later in zip(texts, texts[1:], strict=False)
            if later != earlier and later.startswith(earlier[:20]) and earlier[-1] not in ".?!"
        ]
        for number, draft in enumerate(dict.fromkeys(drafts)):
            records.append({
                "id": f"draft:{utterance}:{number}",
                "kind": "draft",
                "conversation": conversations.get(utterance, utterance),
                "date": None,
                "text": draft,
                "words": len(draft.split()),
                "round1": SILENCE,
                "judged": None,
            })  # fmt: skip
    return records


def split_of(conversation: str) -> str:
    """Returns `real_val` when the SHA-256 digest of `conversation` is even, else `real_test`."""
    digest = hashlib.sha256(conversation.encode()).digest()
    return "real_val" if digest[0] % 2 == 0 else "real_test"


def write_rows(folder: Path, name: str, rows: list[dict]) -> None:
    """Writes `rows` as JSON lines to `folder/name`."""
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    (folder / name).write_text("".join(line + "\n" for line in lines))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    folder = args.data / "reflex"
    folder.mkdir(parents=True, exist_ok=True)
    rows = owner_rows(args.data, judgements(args.data)) + draft_rows(args.data)
    write_rows(folder, "real.jsonl", rows)
    for split in ("real_val", "real_test"):
        write_rows(
            folder, f"{split}.jsonl", [r for r in rows if split_of(r["conversation"]) == split]
        )
    drafts = sum(row["kind"] == "draft" for row in rows)
    print(f"{len(rows)} rows, {drafts} drafts, written to {folder}")
    print(f"round-1 classes {dict(Counter(row['round1'] for row in rows))}")


if __name__ == "__main__":
    main()
