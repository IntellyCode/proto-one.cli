"""Builds the v3 real rows `<data>/reflex/v3/real.jsonl` from the owner's turns.

Inputs under `<data>`: `jarvis.db` (read-only), `logs/debug*.log`, and `reflex/` with the labelled
turns `real.jsonl` and `real.v1.jsonl` and the votes `votes_real.json`. The steps:

1. Each labelled turn and unfinished draft becomes a v3 row whose `prev` is the assistant's last
   line before it in the turns table; the assistant's name and its aliases read `{A}` and the
   forms of address `{U}`.
2. Owner turns and drafts after the newest labelled turn become `live` rows; three blind votes
   (`live_votes.json`) give their labels by majority.
3. Three blind votes with the previous line shown (`ctx_votes.json`) cover the rows the previous
   line can change; where their majority differs from a row's label, the row keeps its label
   unless `<data>/reflex/v3/hand_labels.json` (`{"<row id>": "<class>"}`) names another.
   The file also relabels any other row it lists and labels live rows without a majority.

Cached vote files are reused. Run: python -m tools.reflex.build_real [--data <data folder>]
[--owner <the owner's first name>]
"""

import argparse
import ast
import asyncio
import json
import random
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from tools.reflex.common import CLASSES, DEFINITIONS, FAMILY, ROOT, ask, json_in, reflex_dir, v3_dir

TEACHER = "claude-sonnet-5-5"
ALIASES = [
    "Jarvis", "Jarba", "Jorvis", "Jervis", "Darvis", "Javis", "Harvis", "Jandis", "Jarby", "Jarve",
    "Garvin", "Narvis", "Garvis", "Charvis", "Ervis", "Jerus", "Garris", "Carvis", "Jarvik",
    "Jarvison",
]  # fmt: skip
NAME_RE = re.compile(r"\b(?:" + "|".join(ALIASES) + r")(?=\W|$)", re.I)
TRANSCRIPT = re.compile(r"Transcript read: utt=(\S+) words=\d+ at=\S+ text=(.*)$")
REFLEX_LINE = re.compile(
    r"Reflex: utt=(\S+) text=(.*?) (?:speak=(\S+) )?class=(\S+) p=(\S+) (?:fired=(\w+) )?phrase=(.*?) took_s="
)
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CONTEXT_LABELS = {
    "statement",
    "go_ahead",
    "stop_enough",
    "understood",
    "good_night",
    "goodbye",
    "thanks",
}
MAYBE_SYMPATHY = {"pushback", "correction", "silence_not_for_me", "clarify"}
SHORT_WORDS = 6
TROUBLE = re.compile(
    r"\b(sick|ill|tired|exhausted|awful|terrible|horrible|broke|broken|lost|crash\w*|fail\w*|"
    r"stress\w*|annoy\w*|frustrat\w*|headache|pain|sleep\w*|insomnia|ugh|damn|sucks?|worr\w*|"
    r"upset|sad|stuck|bad news|unfortunately|can't|cannot|won't|hate|problem|trouble|mess\w*|"
    r"late|behind|overwhelm\w*|anxious|nervous|died|ruined|ate my)\b",
    re.I,
)
VOTE_SEEDS = (11, 22, 33)


def mask_user(text: str) -> str:
    """Returns the owner's text with the assistant's name and aliases as `{A}`."""
    text = re.sub(r"^Travis(?=,)", "Jarvis", text)
    text = NAME_RE.sub("{A}", text)
    return re.sub(r"(?<=, )[Ss]ervice(?=,)", "{A}", re.sub(r"^[Ss]ervice(?=\W)", "{A}", text))


def mask_prev(text: str, address: re.Pattern) -> str:
    """Returns the assistant's line with its name as `{A}` and forms of address as `{U}`."""
    return address.sub("{U}", NAME_RE.sub("{A}", text))


def address_pattern(owner: str | None) -> re.Pattern:
    """Returns the pattern of the forms of address: `sir` and the owner's first name."""
    return re.compile(
        r"\b(?:" + "|".join(["sir", *([re.escape(owner)] if owner else [])]) + r")\b", re.I
    )


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def prev_lines(db: sqlite3.Connection) -> dict[str, str | None]:
    """Returns, for each user turn id, the text of the assistant's last line before it."""
    rows = db.execute(
        "SELECT turn_id, conversation_id, speaker, text FROM turns WHERE off_record=0 "
        "ORDER BY conversation_id, t_start"
    ).fetchall()
    out, last, conv = {}, None, None
    for tid, c, speaker, text in rows:
        if c != conv:
            conv, last = c, None
        if speaker == "assistant":
            last = text
        else:
            out[tid] = last
    return out


def draft_reads(data: Path) -> list[tuple[str, str]]:
    """Returns the (utterance, text) of every draft a pause read that the utterance later extended."""
    reads: dict[str, list[str]] = defaultdict(list)
    for log in sorted((data / "logs").glob("debug*.log")):
        for line in log.read_text(errors="replace").splitlines():
            found = TRANSCRIPT.search(line)
            if found is None:
                continue
            text = ast.literal_eval(found.group(2)).strip()
            if text and (not reads[found.group(1)] or reads[found.group(1)][-1] != text):
                reads[found.group(1)].append(text)
    drafts = []
    for utt, texts in reads.items():
        for earlier, later in zip(texts, texts[1:], strict=False):
            if later != earlier and later.startswith(earlier[:20]) and earlier[-1] not in ".?!":
                drafts.append((utt, earlier))
    return list(dict.fromkeys(drafts))


def ulid_seconds(ident: str) -> float:
    """Returns the creation time in seconds that the ULID of `ident` encodes."""
    value = 0
    for ch in ident.split("-", 1)[1][:10]:
        value = value * 32 + CROCKFORD.index(ch)
    return value / 1000


def played_classes(data: Path) -> dict[str, list[str]]:
    """Returns, per utterance id, the classes whose phrase the reflex played, in log order."""
    out: dict[str, list[str]] = {}
    for log in sorted((data / "logs").glob("debug*.log")):
        for line in log.read_text(errors="replace").splitlines():
            found = REFLEX_LINE.search(line)
            if found is None:
                continue
            utt, _, _, klass, _, fired, phrase = found.groups()
            if (fired == "True") if fired else (phrase != "None"):
                out.setdefault(utt, []).append(klass)
    return out


def row_of(
    item_id: str, source: str, group: str, prev: str | None, user: str, label: str | None, **extra
) -> dict:
    """Returns a v3 row of the owner's voice."""
    return {
        "id": item_id, "source": source, "group": group, "prev": prev, "user": user, "others": [],
        "persona": "owner", "conversation": group, "assistant_style": "jarvis", "scenario": None,
        "trap": None, "label": label, "family": FAMILY[label] if label else None,
        "words": len(user.split()), **extra,
    }  # fmt: skip


def convert(data: Path, db: sqlite3.Connection, address: re.Pattern) -> list[dict]:
    """Returns the labelled turns and drafts of `<data>/reflex/real.jsonl` as v3 rows."""
    reflex = reflex_dir(data)
    first = read_jsonl(reflex / "real.v1.jsonl")
    votes_all = json.loads((reflex / "votes_real.json").read_text())
    vote_of = {row["turn_id"]: votes_all[f"r{i}"][:3] for i, row in enumerate(first)}
    prev_of = prev_lines(db)
    utt_turn = dict(
        db.execute("SELECT utterance_id, turn_id FROM turns WHERE utterance_id IS NOT NULL")
    )
    utt_conv = dict(
        db.execute("SELECT utterance_id, conversation_id FROM turns WHERE utterance_id IS NOT NULL")
    )
    draft_key: dict[tuple[str, str], str] = {}
    for utt, text in draft_reads(data):
        draft_key.setdefault((utt_conv.get(utt, utt), text), utt)
    rows = []
    for item in read_jsonl(reflex / "real.jsonl"):
        label = "presence_check" if item["label"] == "vocative" else item["label"]
        if item["source"] == "turn":
            prev, source = prev_of.get(item["turn_id"]), "real"
        else:
            turn = utt_turn.get(draft_key.get((item["conversation_id"], item["text"])))
            prev, source = (prev_of.get(turn) if turn else None), "real_draft"
        votes = [
            "presence_check" if v == "vocative" else v for v in vote_of.get(item["turn_id"], [])
        ]
        rows.append(
            row_of(
                item["turn_id"], source, item["conversation_id"],
                mask_prev(prev, address) if prev else None, mask_user(item["text"]), label,
                votes=votes,
            )
        )  # fmt: skip
    return rows


def live_rows(
    data: Path, db: sqlite3.Connection, rows: list[dict], address: re.Pattern
) -> list[dict]:
    """Returns the owner turns and drafts after the newest labelled turn, without labels."""
    prev_of = prev_lines(db)
    cutoff = db.execute(
        "SELECT t_start FROM turns WHERE turn_id=?",
        (max(r["id"] for r in rows if r["source"] == "real"),),
    ).fetchone()[0]
    known = {r["id"] for r in rows}
    turns = db.execute(
        "SELECT turn_id, conversation_id, text FROM turns WHERE speaker='user' AND channel='voice' "
        "AND off_record=0 AND t_start>? ORDER BY t_start",
        (cutoff,),
    ).fetchall()
    utt_conv = dict(
        db.execute("SELECT utterance_id, conversation_id FROM turns WHERE utterance_id IS NOT NULL")
    )
    utt_turn = dict(
        db.execute("SELECT utterance_id, turn_id FROM turns WHERE utterance_id IS NOT NULL")
    )
    played = played_classes(data)
    live = []
    for tid, conv, text in turns:
        if tid in known or not text.strip():
            continue
        prev = prev_of.get(tid)
        live.append(row_of(tid, "live", conv, mask_prev(prev, address) if prev else None,
                           mask_user(text.strip()), None, reflex_played=played.get(tid, [])))  # fmt: skip
    for n, (utt, text) in enumerate(draft_reads(data)):
        if ulid_seconds(utt) <= cutoff:
            continue
        turn = utt_turn.get(utt)
        prev = prev_of.get(turn) if turn else None
        live.append(row_of(f"draftlive{n}", "live_draft", utt_conv.get(utt, utt),
                           mask_prev(prev, address) if prev else None, mask_user(text), None,
                           reflex_played=played.get(utt, [])))  # fmt: skip
    return live


def teacher_system() -> str:
    """Returns the system prompt of the blind teacher, who sees the assistant's previous line."""
    return f"""You label what the owner said to his voice assistant with the class of the short spoken sound the assistant should make first. Utterances are speech-to-text output of the owner's voice; they may hold recognition errors. In the text, {{A}} stands for the assistant's name and {{U}} for the assistant's form of address to the owner.

Classes:
{DEFINITIONS}
For each item you see: id, the assistant's previous line ("prev", null when the conversation starts with the owner) and the owner's words ("user"). Every label is judged from the owner's words in the light of the assistant's previous line. For a long utterance judge the speech act of the whole, usually its end. When two classes fit, pick the one whose sound still fits the other.

Answer with a JSON object only: {{"<id>": "<class>", ...}} covering every id, each class one of: {", ".join(CLASSES)}."""


def render(row: dict) -> str:
    """Returns the prompt block of one row."""
    prev = row.get("prev")
    if prev and len(prev) > 600:
        prev = "[...] " + prev[-600:]
    words = row["user"].split()
    user = (
        row["user"]
        if len(words) <= 300
        else " ".join(words[:100]) + " [...] " + " ".join(words[-200:])
    )
    return f"id {row['id']}\nprev: {json.dumps(prev, ensure_ascii=False)}\nuser: {json.dumps(user, ensure_ascii=False)}\n"


async def vote(
    rows: list[dict], seed: int, system: Path, batch: int = 40, parallel: int = 3
) -> dict[str, str]:
    """Returns one blind vote per row id, in shuffled batches of about `batch`."""
    shuffled = rows[:]
    random.Random(seed).shuffle(shuffled)
    batches = [shuffled[i : i + batch] for i in range(0, len(shuffled), batch)]
    sem = asyncio.Semaphore(parallel)

    async def one(items: list[dict]) -> dict[str, str]:
        out = await ask(system, "\n".join(render(r) for r in items), TEACHER, "low", sem)
        try:
            return json_in(out) or {}
        except Exception:  # noqa: BLE001
            return {}

    labels: dict[str, str] = {}
    for result in await asyncio.gather(*(one(b) for b in batches)):
        labels.update(result)
    for _ in range(3):
        missing = [r for r in shuffled if labels.get(r["id"]) not in CLASSES]
        if not missing:
            break
        for k in range(0, len(missing), 10):
            labels.update(await one(missing[k : k + 10]))
    return {k: v for k, v in labels.items() if v in CLASSES}


def three_votes(rows: list[dict], system: Path, cache: Path) -> dict[str, list[str | None]]:
    """Returns three blind votes per row id, read from `cache` when it exists."""
    if cache.exists():
        return json.loads(cache.read_text())

    async def run() -> list[dict[str, str]]:
        return [await vote(rows, seed, system) for seed in VOTE_SEEDS]

    passes = asyncio.run(run())
    votes = {r["id"]: [p.get(r["id"]) for p in passes] for r in rows}
    cache.write_text(json.dumps(votes))
    return votes


def majority(votes: list[str | None]) -> str | None:
    """Returns the label two or more votes share, else None."""
    top = Counter(v for v in votes if v).most_common(1)
    return top[0][0] if top and top[0][1] >= 2 else None


def context_pick(rows: list[dict]) -> list[dict]:
    """Returns the rows the previous line can change: short, context-bound or trouble-like."""
    return [
        r for r in rows
        if r["source"] in ("real", "real_draft")
        and (r["words"] <= SHORT_WORDS or r["label"] in CONTEXT_LABELS | MAYBE_SYMPATHY or TROUBLE.search(r["user"]))
    ]  # fmt: skip


def relabel(row: dict, label: str) -> None:
    """Sets the label and family of `row`, keeping the earlier label as `label_v2`."""
    if label != row["label"]:
        row.setdefault("label_v2", row["label"])
    row["label"], row["family"] = label, FAMILY[label]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--owner", default=None)
    args = parser.parse_args(argv)
    data, v3 = args.data, v3_dir(args.data)
    v3.mkdir(parents=True, exist_ok=True)
    system = v3 / "teacher_system_v3.md"
    system.write_text(teacher_system())
    address = address_pattern(args.owner)
    db = sqlite3.connect(f"file:{data / 'jarvis.db'}?mode=ro", uri=True)
    rows = convert(data, db, address)
    live = live_rows(data, db, rows, address)
    live_votes = three_votes(live, system, v3 / "live_votes.json")
    for row in live:
        row["votes"] = live_votes[row["id"]]
        winner = majority(row["votes"])
        if winner:
            row["label"], row["family"] = winner, FAMILY[winner]
    rows += live
    pick = context_pick(rows)
    context = three_votes(pick, system, v3 / "ctx_votes.json")
    by_id = {r["id"]: r for r in rows}
    for row_id, votes in context.items():
        by_id[row_id]["votes_ctx"] = votes
    hand_file = v3 / "hand_labels.json"
    hand = json.loads(hand_file.read_text()) if hand_file.exists() else {}
    for row_id, label in hand.items():
        relabel(by_id[row_id], label)
    unlabelled = [r for r in rows if r["label"] is None]
    rows = [r for r in rows if r["label"] is not None]
    write_jsonl(v3 / "real.jsonl", rows)
    print(
        len(rows),
        Counter(r["source"] for r in rows),
        "rows;",
        len(unlabelled),
        "live rows without a label",
    )
    disagree = [i for i, v in context.items() if majority(v) != by_id[i]["label"] and i not in hand]
    print(len(disagree), "context disagreements without a hand label")


if __name__ == "__main__":
    main()
