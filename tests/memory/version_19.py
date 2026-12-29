"""A version-19 database file with every kind of row, written in frozen SQL."""

import json
import math
import sqlite3
from pathlib import Path

import numpy as np
import sqlite_vec

from jarvis.memory.migrations.to_19 import SCHEMA

NOW = 1_760_000_000.0
TURNS_PER_CONVERSATION = 30
VECTOR_TABLES = """
CREATE VIRTUAL TABLE turn_vec USING vec0(turn_id TEXT PRIMARY KEY, embedding float[768]);
CREATE VIRTUAL TABLE memory_vec USING vec0(
  memory_id TEXT PRIMARY KEY, embedding float[768], kind TEXT, status TEXT);
"""

TERMS = [
    ("L-jarvis", "shared", "Jarvis", "name", "active"),
    ("L-gilboa", "shared", "Gilboa", "name", "active"),
    ("L-knightian", "shared", "Knightian", "name", "active"),
    ("L-alex", "shared", "Alex", "name", "active"),
    ("L-mukherjee", "shared", "Mukherjee", "name", "known"),
    ("L-gilbert", "shared", "Gilbert", "name", "known"),
    ("L-gilbo", "shared", "Gilbo", "name", "retired"),
]
ALIASES = [
    ("AL-1", "L-jarvis", "Jarba", "active"),
    ("AL-2", "L-jarvis", "Jervis", "blocked"),
    ("AL-3", "L-knightian", "nigh tian", "active"),
    ("AL-4", "L-gilboa", "Bilboa", "candidate"),
    ("AL-5", "L-gilboa", "Jilbo", "retired"),
    ("AL-6", "L-mukherjee", "Mukkers", "active"),
    ("AL-7", "L-gilbo", "Gilbow", "blocked"),
]


def build(path: Path, turns: int = 90, runs: int = 40, pause_bytes: int = 20_000) -> None:
    """Writes a version-19 file at `path`.

    Args:
        path: Where the database goes.
        turns: The turns, in conversations of `TURNS_PER_CONVERSATION`; every second one is the
            owner's.
        runs: The rows of `sdk_runs`.
        pause_bytes: The size of each of the hundred rows of `pauses`, the bulk a step drops.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.enable_load_extension(True)
    sqlite_vec.load(connection)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.executescript(SCHEMA + VECTOR_TABLES)
    with connection:
        _conversations(connection, turns)
        _turns(connection, turns)
        _words(connection)
        _later(connection)
        _notices(connection)
        _dead(connection, runs, pause_bytes)
        connection.execute("PRAGMA user_version = 19")
    connection.close()


def turn_ts(number: int) -> float:
    """Returns the start time of the turn `number`."""
    return NOW + 10.0 * number


def _conversations(connection: sqlite3.Connection, turns: int) -> None:
    count = (turns - 1) // TURNS_PER_CONVERSATION + 1
    connection.executemany(
        "INSERT INTO conversations (conversation_id, started_ts, ended_ts, n_turns) "
        "VALUES (?, ?, ?, ?)",
        [
            (
                f"C-{i:05d}",
                turn_ts(i * TURNS_PER_CONVERSATION),
                turn_ts((i + 1) * TURNS_PER_CONVERSATION) - 1 if i + 1 < count else None,
                TURNS_PER_CONVERSATION,
            )
            for i in range(count)
        ],
    )


def _turns(connection: sqlite3.Connection, turns: int) -> None:
    rows = []
    for i in range(turns):
        user = i % 2 == 0
        rows.append(
            {
                "turn_id": f"T-{i:06d}",
                "conversation_id": f"C-{i // TURNS_PER_CONVERSATION:05d}",
                "speaker": "user" if user else "assistant",
                "channel": "text" if i % 5 == 0 else "voice",
                "t_start": turn_ts(i),
                "t_end": turn_ts(i) + 2,
                "text": f"invented sentence {i} about the lease",
                "was_interrupted": i % 17 == 0,
                "bridge_source": "clip_bank" if i == 3 else "none",
                "bridge_text": "One moment." if i == 3 else None,
                "injected_ids": "[]",
                "created_ts": turn_ts(i) + 2,
                "utterance_id": f"U-{i}",
                "raw_text": f"raw {i}",
                "person_id": "owner" if user else None,
                "addressee_id": None if user else "owner",
                "off_record": i % 31 == 7,
                "source": "owner" if user else "system1",
                "opener_text": "invented" if i % 9 == 1 else None,
                "latency_to_first_audio_ms": None if user else 700.0,
                "end_of_turn_mode": "text" if i % 5 == 0 else "confident",
            }
        )
    columns = list(rows[0])
    connection.executemany(
        f"INSERT INTO turns ({', '.join(columns)}) "
        f"VALUES ({', '.join(':' + column for column in columns)})",
        rows,
    )
    connection.execute("INSERT INTO turn_fts (turn_fts) VALUES ('rebuild')")


def _words(connection: sqlite3.Connection) -> None:
    """The owner's name, the lexicon and the corrections of turns."""
    connection.executemany(
        "INSERT INTO persons (person_id, name, created_ts) VALUES (?, ?, ?)",
        [("owner", "Alex Moreau", NOW), ("P-1", "Sam", NOW)],
    )
    connection.executemany(
        "INSERT INTO lexicon_terms (term_id, person_id, term, kind, source, state, created_ts) "
        "VALUES (?, ?, ?, ?, 'wiki', ?, ?)",
        [(*term, NOW) for term in TERMS],
    )
    connection.executemany(
        "INSERT INTO lexicon_aliases (alias_id, term_id, person_id, alias, state, confidence, "
        "created_ts) VALUES (?, ?, 'owner', ?, ?, 0.9, ?)",
        [(*alias, NOW) for alias in ALIASES],
    )
    connection.executemany(
        "INSERT INTO lexicon_events (event_id, turn_id, raw_span, term_id, alias_id, cost, "
        "method, start_ts, end_ts, ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("E-1", "T-000000", "nigh tian", "L-knightian", "AL-3", 0.0, "alias", 1.0, 2.0, NOW),
            ("E-2", "T-000000", "Jilbo", "L-gilboa", None, 0.2, "fuzzy", 3.0, 4.0, NOW),
            ("E-3", "T-absent", "Jilbo", "L-gilboa", None, 0.2, "fuzzy", 3.0, 4.0, NOW),
        ],
    )


def _later(connection: sqlite3.Connection) -> None:
    """Intentions, exchange summaries, forgotten memories and the reflector's positions."""
    rows = [
        ("I-open", "say", "call the lease office", "clock", NOW + 100, None, "open"),
        ("I-later", "say", "water the plants", "clock", NOW + 10**9, None, "open"),
        ("I-done", "say", "send the draft", "clock", NOW + 100, None, "done"),
        ("I-dropped", "say", "buy stamps", "clock", NOW + 100, None, "dropped"),
        ("I-cue", "say", "bring the folder", "cue", NOW + 100, "the grant comes up", "open"),
        ("I-night", "night", "read about ambiguity", "night", None, None, "open"),
    ]
    connection.executemany(
        "INSERT INTO intentions (intention_id, kind, text, trigger, due_ts, cue, status, "
        "created_ts, turn_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'T-000001')",
        [(*row, NOW + i) for i, row in enumerate(rows)],
    )
    connection.executemany(
        "INSERT INTO exchange_summaries (ref, conversation_id, ts, summary) VALUES (?, ?, ?, ?)",
        [(f"T-{i:06d}", "C-00000", turn_ts(i), f"Searched mail {i}.") for i in (1, 3, 5)],
    )
    connection.executemany(
        "INSERT INTO memories (id, kind, text, attrs, importance, last_accessed_ts, created_ts, "
        "source_turn_ids, author) VALUES (?, 'fact', 'a fact', ?, 0.5, 1, 1, ?, 'x')",
        [
            ("M-1", '{"forgotten": 1}', json.dumps(["T-000002", "T-000004"])),
            ("M-2", "{}", json.dumps(["T-000006"])),
        ],
    )
    connection.executemany(
        "INSERT INTO kv VALUES (?, ?, ?)",
        [
            ("memory_pass.last_ts", repr(turn_ts(40)), NOW),
            ("memory_pass.exchange_id", "2", NOW),
            ("memory_pass.intention.lease", "I-open", NOW),
            ("usage.pause", "{}", NOW),
            ("heartbeat.wikis", "[]", NOW),
        ],
    )


def _notices(connection: sqlite3.Connection) -> None:
    """Waiting and told notices, and the older rows whose delivery still counts."""
    rows = [
        ("notice:N-wait", "status", "N-wait", "still to say", NOW + 1, math.inf, "deferred"),
        ("notice:N-lapse", "session", "N-lapse", "lapses", NOW + 2, NOW + 3, "deferred"),
        ("notice:N-told", "intention", "N-told", "said", NOW + 3, math.inf, "delivered"),
        ("notice:N-both", "status", "N-both", "waits in vain", NOW + 4, math.inf, "deferred"),
        ("Q-1", "worker", "K-told", "old news", 1.0, 2.0, "delivered"),
        ("Q-2", "worker", "K-told", "old news again", 3.0, 4.0, "delivered"),
        ("Q-3", "worker", "K-refused", "unwanted", 1.0, 2.0, "refused"),
        ("Q-4", "worker", "N-both", "said before", 1.0, 2.0, "delivered"),
    ]
    connection.executemany(
        "INSERT INTO proposals (proposal_id, source, source_ref, priority, text, created_ts, "
        "expires_ts, outcome) VALUES (?, ?, ?, 2, ?, ?, ?, ?)",
        rows,
    )


def _dead(connection: sqlite3.Connection, runs: int, pause_bytes: int) -> None:
    """SDK runs, and rows of the tables no code reads."""
    connection.executemany(
        "INSERT INTO sdk_runs VALUES (?, 'responder', 'sonnet', 'medium', ?, ?, ?, 1, 0.01, "
        "'end_turn', 0)",
        [(f"S-{i}", f"J-{i}", NOW + i, NOW + i + 1) for i in range(runs)],
    )
    connection.executemany(
        "INSERT INTO pauses (pause_id, conversation_id, started_ts, ended_ts, verdict, ticks, "
        "outcome) VALUES (?, 'C-00000', 1, 2, 'commit', ?, 'committed')",
        [(f"P-{i}", "x" * pause_bytes) for i in range(100)],
    )
    connection.execute("INSERT INTO humour_attempts VALUES ('T-000001', 'pun', NULL, 1.0)")
    vector = np.ones(768, dtype=np.float32).tobytes()
    connection.executemany(
        "INSERT INTO turn_vec VALUES (?, ?)", [(f"T-{i:06d}", vector) for i in range(20)]
    )
    connection.execute("INSERT INTO memory_vec VALUES ('M-1', ?, 'fact', 'active')", (vector,))
