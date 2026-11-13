import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import sqlite_vec

from jarvis.contracts import MemoryKind, MemoryOp, TurnRecord
from jarvis.memory.database import Database
from tests.contracts.samples import TURN_RECORD

ROUND_1_SCHEMA = (Path(__file__).parent / "round_1_schema.sql").read_text()
ROUND_2_SCHEMA = (Path(__file__).parent / "round_2_schema.sql").read_text()

ROUND_1_ROWS = """
INSERT INTO conversations VALUES ('C-1', 1000.0, 1100.0, 2, NULL, NULL);
INSERT INTO turns (turn_id, conversation_id, speaker, channel, t_start, t_end, text, created_ts)
  VALUES ('T-1', 'C-1', 'user', 'voice', 1000.0, 1001.0, 'where does Denis live', 1001.0);
INSERT INTO turn_fts (rowid, text) SELECT rowid, text FROM turns;
INSERT INTO pauses (pause_id, conversation_id, turn_id, started_ts, ended_ts, verdict, ticks,
  outcome) VALUES ('P-1', 'C-1', 'T-1', 1001.0, 1001.6, 'commit', '[]', 'committed');
INSERT INTO memories (rowid, id, kind, text, importance, last_accessed_ts, created_ts, status,
  author) VALUES (5, 'M-1', 'fact', 'Alex lives in Munich', 0.5, 1000.0, 1000.0, 'archived',
  'sleep_agent');
INSERT INTO memories (rowid, id, kind, text, importance, last_accessed_ts, created_ts,
  supersedes_id, author) VALUES (9, 'M-2', 'fact', 'Denis lives in Berlin', 0.5, 1100.0, 1100.0,
  'M-1', 'sleep_agent');
INSERT INTO memories (rowid, id, kind, text, attrs, importance, last_accessed_ts, created_ts,
  author, run_id) VALUES (12, 'M-3', 'lesson', 'Keep answers brief.', '{"stage": "principle"}',
  0.7, 1100.0, 1100.0, 'lessons', 'S-1');
INSERT INTO memory_fts (rowid, text) SELECT rowid, text FROM memories;
INSERT INTO principle_revisions (rev_id, principle_id, version, op, author, reason, ts)
  VALUES ('R-1', 'M-3', 1, 'create', 'lessons', 'Denis asked for brevity.', 1100.0);
INSERT INTO worker_tasks (task_id, conversation_id, kind, question, effort, status, created_ts,
  finished_ts) VALUES ('K-1', 'C-1', 'answer', 'Where is Berlin?', 'low', 'done', 1000.0, 1050.0);
INSERT INTO sdk_runs VALUES ('S-1', 'worker', 'opus', 'low', 'K-1', 1000.0, 1050.0, 2, 0.01,
  'end_turn', 0);
INSERT INTO proposals (proposal_id, source, source_ref, priority, text, created_ts, expires_ts,
  outcome) VALUES ('Q-1', 'worker', 'K-1', 2, 'Berlin is in Germany.', 1050.0, 1350.0, 'delivered');
INSERT INTO heartbeat_log (tick_id, tick_type, ts, page, outcome)
  VALUES ('H-1', 'wiki_read', 1200.0, 'AmbiguityWiki/wiki/sources/knight.md', 'quiet');
INSERT INTO presence_log VALUES (1000.0, 1, 'owner', 'agent', 'sitting', 1.0);
INSERT INTO presence_rollup VALUES (960.0, 1.0, 'sitting', NULL, NULL, 30);
INSERT INTO kv VALUES ('sleep.last_long_ts', '1000.0', 1000.0);
"""


ROUND_2_ROWS = """
INSERT INTO turns (turn_id, conversation_id, speaker, channel, t_start, t_end, text, created_ts)
  VALUES ('T-2', 'C-1', 'assistant', 'voice', 1002.0, 1003.0, 'In Berlin.', 1003.0);
INSERT INTO turn_fts (rowid, text) SELECT rowid, text FROM turns WHERE turn_id = 'T-2';
PRAGMA user_version = 2;
"""


def version_1(path: Path):
    """Builds a database in the version-1 schema at `path` with one row in every table."""
    _build(path, ROUND_1_SCHEMA, ROUND_1_ROWS)


def version_2(path: Path):
    """Builds a database in the version-2 schema at `path`.

    It holds a user turn, an assistant turn and three memories.
    """
    _build(path, ROUND_2_SCHEMA, ROUND_1_ROWS + ROUND_2_ROWS)


def _build(path: Path, schema: str, rows: str):
    connection = sqlite3.connect(path)
    connection.enable_load_extension(True)
    sqlite_vec.load(connection)
    connection.executescript(schema)
    connection.executescript(rows)
    vector = np.ones(768, dtype=np.float32).tobytes()
    with connection:
        connection.execute("INSERT INTO turn_vec VALUES ('T-1', ?)", (vector,))
        connection.executemany(
            "INSERT INTO memory_vec VALUES (?, ?, ?, ?)",
            [
                ("M-1", vector, "fact", "archived"),
                ("M-2", vector, "fact", "active"),
                ("M-3", vector, "lesson", "active"),
            ],
        )
    connection.close()


async def corrupt(database: Database, table: str, event: str, assignment: str):
    """Adds a trigger that applies `assignment` to each row of `table` after `event` touches it."""
    await database.run(
        lambda connection: connection.execute(
            f"CREATE TEMP TRIGGER corrupt_{table} AFTER {event} ON {table} "
            f"BEGIN UPDATE {table} SET {assignment} WHERE rowid = NEW.rowid; END"
        )
    )


async def count(database: Database, table: str) -> int:
    """Returns the number of rows of `table`."""
    return await database.run(
        lambda connection: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    )


def turn(
    turn_id: str, conversation_id: str, t_start: float, text: str, **fields: Any
) -> TurnRecord:
    return TURN_RECORD.model_copy(
        update={
            "turn_id": turn_id,
            "conversation_id": conversation_id,
            "t_start": t_start,
            "t_end": t_start + 1.0,
            "created_ts": t_start + 1.0,
            "text": text,
            **fields,
        }
    )


def add(kind: MemoryKind, text: str, importance: float = 0.5, **fields: Any) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind=kind,
        target_id=None,
        text=text,
        importance=importance,
        confidence=None,
        scope=None,
        **fields,
    )


def op(name: str, kind: MemoryKind, target_id: str, **fields: Any) -> MemoryOp:
    return MemoryOp(
        **{
            "op": name,
            "kind": kind,
            "target_id": target_id,
            "text": None,
            "importance": None,
            "confidence": None,
            "scope": None,
            **fields,
        }
    )
