import sqlite3

from tools.reflex.build_real import batches_of, items_from, rows_of, split_of
from tools.reflex.drafts import unfinished_drafts


def test_items_from_keeps_the_voice_turns_of_the_owner_with_their_neighbours():
    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE turns (turn_id TEXT, conversation_id TEXT, speaker TEXT, channel TEXT, "
        "t_start REAL, text TEXT, off_record INTEGER)"
    )
    db.executemany(
        "INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("T-1", "C-1", "assistant", "voice", 1.0, "Good morning, sir.", 0),
            ("T-2", "C-1", "user", "voice", 2.0, "Read my first mail.", 0),
            ("T-3", "C-1", "assistant", "voice", 3.0, "Your first mail is from Anna.", 0),
            ("T-4", "C-1", "user", "voice", 4.0, "   ", 0),
            ("T-5", "C-1", "user", "typed", 5.0, "Typed line.", 0),
            ("T-6", "C-1", "user", "voice", 6.0, "Off the record.", 1),
        ],
    )
    items = items_from(db, since=0.0)
    assert [item["turn_id"] for item in items] == ["T-2"]
    assert items[0]["prev"] == "Good morning, sir."
    assert items[0]["reply"] == "Your first mail is from Anna."


def test_rows_of_labels_the_turns_it_knows_and_appends_the_drafts():
    items = [
        dict(
            turn_id="T-2",
            conversation_id="C-1",
            t=1.0,
            text="Read my first mail.",
            prev="",
            reply="",
        )
    ]
    rows = rows_of(items, {"T-2": "task_lookup"}, [("C-2", "so I was think")])
    assert rows[0]["label"] == "task_lookup"
    assert rows[0]["words"] == 4
    assert rows[0]["source"] == "turn"
    assert rows[1] == dict(
        text="so I was think",
        label="silence_unfinished",
        conversation_id="C-2",
        turn_id="draft0",
        date="",
        words=4,
        source="draft",
        split=split_of("C-2"),
    )
    assert rows_of(items, {"T-2": "not_a_class"}, []) == []


def test_split_is_stable_per_conversation_and_batches_hold_at_most_25_items():
    assert split_of("C-1") == split_of("C-1")
    assert split_of("C-1") in ("val", "test")
    items = [dict(turn_id=f"T-{n}", text="Read it.", prev="", reply="") for n in range(26)]
    assert [len(batch) for batch in batches_of(items)] == [25, 1]


def test_unfinished_drafts_reads_the_transcripts_that_a_later_utterance_extended(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "debug.log").write_text(
        "Transcript read: utt=U-1 words=4 at=10.0 text='so I was think'\n"
        "Transcript read: utt=U-1 words=9 at=11.0 text='so I was thinking about the plan'\n"
        "Transcript read: utt=U-2 words=2 at=12.0 text='Read it.'\n"
    )
    assert unfinished_drafts(tmp_path, {"U-1": "C-1"}) == [("C-1", "so I was think")]
