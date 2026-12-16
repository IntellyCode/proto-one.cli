import json
import sqlite3
import sys
from datetime import datetime

import pytest

from tools import build_reflex_dataset as build

SINCE = datetime(2026, 11, 26).timestamp()
CONVERSATIONS = [f"conversation-{number}" for number in range(12)]


@pytest.fixture
def data(tmp_path):
    """A data folder with a turns table, one answer per owner turn and reflex DEBUG lines."""
    database = sqlite3.connect(tmp_path / "jarvis.db")
    database.execute(
        "CREATE TABLE turns (turn_id TEXT, conversation_id TEXT, speaker TEXT, text TEXT, "
        "t_start REAL, utterance_id TEXT, off_record INTEGER)"
    )
    rows = []
    for number, conversation in enumerate(CONVERSATIONS):
        base = SINCE + 100 * number
        rows.append(
            (f"u{number}", conversation, "user", "Open my calendar.", base, f"U{number}", 0)
        )
        rows.append(
            (f"a{number}", conversation, "assistant", "On it. Opening it.", base + 1, None, 0)
        )
        rows.append(
            (f"x{number}", conversation, "user", "Off the record.", base + 2, f"X{number}", 1)
        )
    database.executemany("INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    database.commit()
    database.close()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "debug.log").write_text(
        "Reflex: utt=U0 text='Open my calendar.' class=task_action p=0.950 fired=True "
        "phrase='On it, sir.' took_s=0.100\n"
        "Transcript read: utt=U1 words=2 at=1 text='Open my'\n"
        "Transcript read: utt=U1 words=4 at=2 text='Open my calendar now'\n"
    )
    return tmp_path


def test_the_turns_are_rows_with_their_round_one_label_and_judgement(data):
    rows = build.owner_rows(data, build.judgements(data))
    assert sorted(row["id"] for row in rows) == sorted(f"u{number}" for number in range(12))
    assert rows[0]["kind"] == "turn" and rows[0]["round1"] == "task_ack"
    assert rows[0]["judged"] == "task_action" and rows[0]["words"] == 3
    assert rows[1]["judged"] is None


def test_an_unfinished_draft_is_a_row_of_the_conversation_of_its_utterance(data):
    [draft] = build.draft_rows(data)
    assert draft["text"] == "Open my"
    assert draft["kind"] == "draft" and draft["round1"] == "silence"
    assert draft["conversation"] == "conversation-1"


def test_the_splits_hold_whole_conversations_and_cover_every_row(data, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["build_reflex_dataset.py", "--data", str(data)])
    build.main()
    rows = [json.loads(line) for line in (data / "reflex/real.jsonl").read_text().splitlines()]
    val = [json.loads(line) for line in (data / "reflex/real_val.jsonl").read_text().splitlines()]
    test = [json.loads(line) for line in (data / "reflex/real_test.jsonl").read_text().splitlines()]
    assert len(rows) == 13
    assert len(val) + len(test) == len(rows)
    assert not {row["conversation"] for row in val} & {row["conversation"] for row in test}
    assert val and test


def test_a_rerun_writes_the_same_files(data, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["build_reflex_dataset.py", "--data", str(data)])
    build.main()
    first = (data / "reflex/real.jsonl").read_text()
    build.main()
    assert (data / "reflex/real.jsonl").read_text() == first


def test_a_conversation_has_one_split_for_every_run():
    assert build.split_of("conversation-3") == build.split_of("conversation-3")
    assert build.split_of("conversation-3") in {"real_val", "real_test"}
