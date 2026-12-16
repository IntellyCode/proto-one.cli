"""The unfinished drafts of the owner's utterances and the conversation of each utterance."""

import ast
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

TRANSCRIPT = re.compile(r"Transcript read: utt=(\S+) words=\d+ at=\S+ text=(.*)$")


def utterance_conversations(data: Path) -> dict[str, str]:
    """Returns the conversation of each utterance id the turns table knows, read-only."""
    database = sqlite3.connect(f"file:{data / 'jarvis.db'}?mode=ro", uri=True)
    rows = database.execute(
        "SELECT utterance_id, conversation_id FROM turns WHERE utterance_id IS NOT NULL"
    ).fetchall()
    database.close()
    return dict(rows)


def unfinished_drafts(data: Path, conversations: dict[str, str]) -> list[tuple[str, str]]:
    """Returns the drafts a pause read that the utterance later extended, as (conversation, text).

    The transcripts come from `<data>/logs/debug*.log`. A draft counts when it ends without a
    sentence mark.
    """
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
    for utterance, texts in reads.items():
        for earlier, later in zip(texts, texts[1:], strict=False):
            if later != earlier and later.startswith(earlier[:20]) and earlier[-1] not in ".?!":
                drafts.append((conversations.get(utterance, utterance), earlier))
    return list(dict.fromkeys(drafts))
