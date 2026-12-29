"""The step to version 20, its text frozen.

The step keeps the tables the assistant reads and writes the owner's words to files.
"""

import os
import sqlite3
import time
import unicodedata
from pathlib import Path

import yaml

from jarvis.memory.migrations import to_19
from jarvis.memory.migrations.migration_error import MigrationError

SCHEMA = (Path(__file__).parent / "schema_20.sql").read_text()

LEXICON_FILE = "lexicon.yaml"
KNOWN_FILE = "lexicon_known.txt"
LEXICON_HEADER = (
    "# Your names and terms. Jarvis adds each correction at the end; the later entry wins.\n"
)

REBUILT = ("conversations", "turns", "intentions")
KEPT = (*REBUILT, "corrections", "exchange_summaries", "notices", "sdk_runs", "kv")

VECTOR_TABLES = ("turn_vec", "memory_vec")

OWNER_NAME = """
INSERT OR REPLACE INTO kv (key, value, updated_ts)
SELECT 'owner.name', name, created_ts FROM persons WHERE person_id = 'owner' AND name IS NOT NULL
"""

# The keys that parts of the assistant read; every other key served the tables that leave.
KEEP_KEYS = """
DELETE FROM kv
WHERE key NOT GLOB 'memory_pass.*' AND key NOT IN ('owner.name', 'usage.pause')
"""

COPY_CONVERSATIONS = """
INSERT INTO conversations (rowid, conversation_id, started_ts, ended_ts)
SELECT rowid, conversation_id, started_ts, ended_ts FROM conversations_19
"""

# The source turns of a forgotten memory are off the record; a bridge's words lead the turn's text.
COPY_TURNS = """
INSERT INTO turns (
  rowid, turn_id, conversation_id, speaker, channel, t_start, t_end, text, was_interrupted,
  interrupted_at_fraction, latency_to_first_audio_ms, stt_mean_confidence, end_of_turn_mode,
  created_ts, utterance_id, raw_text, off_record, source, opener_text
)
SELECT
  rowid, turn_id, conversation_id, speaker, channel, t_start, t_end,
  CASE WHEN COALESCE(bridge_text, '') = '' THEN text
       WHEN text = '' THEN bridge_text
       ELSE bridge_text || ' ' || text END,
  was_interrupted, interrupted_at_fraction, latency_to_first_audio_ms, stt_mean_confidence,
  end_of_turn_mode, created_ts, utterance_id, raw_text,
  off_record OR turn_id IN (
    SELECT j.value FROM memories f, json_each(f.source_turn_ids) j
    WHERE json_extract(f.attrs, '$.forgotten') IS NOT NULL AND j.value IS NOT NULL
  ),
  source, opener_text
FROM turns_19
"""

COPY_CORRECTIONS = """
INSERT INTO corrections (turn_id, raw_span, term, method, cost, start_ts, end_ts)
SELECT e.turn_id, e.raw_span, COALESCE(t.term, e.raw_span), e.method, e.cost,
  COALESCE(e.start_ts, e.ts), COALESCE(e.end_ts, e.ts)
FROM lexicon_events e LEFT JOIN lexicon_terms t ON t.term_id = e.term_id
WHERE e.turn_id IN (SELECT turn_id FROM turns)
ORDER BY e.rowid
"""

TURN_CORRECTIONS = (
    "SELECT COUNT(*) FROM lexicon_events WHERE turn_id IN (SELECT turn_id FROM turns)"
)

# A time fires an intention only when its trigger named the clock; a cue joins the text.
COPY_INTENTIONS = """
INSERT INTO intentions (rowid, intention_id, text, due_ts, status, created_ts, done_ts)
SELECT rowid, intention_id,
  CASE WHEN COALESCE(cue, '') IN ('', text) THEN text ELSE text || ' (when ' || cue || ')' END,
  CASE WHEN trigger IN ('clock', 'both') THEN due_ts END,
  status, created_ts, done_ts
FROM intentions_19
"""

COPY_NOTICES = """
INSERT INTO notices (key, kind, text, ts, expires_ts)
SELECT source_ref, source, COALESCE(text, instruction, ''), created_ts, NULLIF(expires_ts, 9e999)
FROM proposals WHERE proposal_id LIKE 'notice:%'
ORDER BY created_ts, rowid
"""

# A key delivered by any row, its own notice row included, stays told.
COPY_TOLD = """
INSERT OR IGNORE INTO notices (key, kind, text, ts, expires_ts, told_ts)
SELECT source_ref, source, COALESCE(text, instruction, ''), MIN(created_ts), NULL,
  MAX(COALESCE(resolved_ts, created_ts))
FROM proposals WHERE outcome = 'delivered' AND proposal_id NOT LIKE 'notice:%'
GROUP BY source_ref
"""

TELL_WAITING = """
UPDATE notices SET told_ts = (
  SELECT MAX(COALESCE(resolved_ts, created_ts)) FROM proposals
  WHERE outcome = 'delivered' AND source_ref = notices.key
)
WHERE told_ts IS NULL
"""

NOTICE_KEYS = """
SELECT COUNT(DISTINCT source_ref) FROM proposals
WHERE proposal_id LIKE 'notice:%' OR outcome = 'delivered'
"""


def run(
    connection: sqlite3.Connection, version: int, data_dir: Path, config_dir: Path | None
) -> None:
    """Rewrites a version-19 database in the open transaction and writes the lexicon's files.

    Conversations, turns, their corrections, exchange summaries, intentions, notices, SDK runs
    and the keys of `kv` in use keep their rows; the owner's name joins `kv`. Every other table
    is dropped. Before the transaction commits, `<data_dir>/lexicon.yaml` and
    `lexicon_known.txt` hold the lexicon.

    Args:
        connection: The database, in a transaction with foreign keys off.
        version: The file's `user_version`.
        data_dir: The folder of the database file, which takes the lexicon's files.
        config_dir: Unused by this step.

    Raises:
        MigrationError: A copied table holds another row count than its source.
    """
    to_19.ensure_schema(connection)
    for table in REBUILT:
        connection.execute(f"ALTER TABLE {table} RENAME TO {table}_19")
    connection.execute("DROP INDEX IF EXISTS turns_conv_ts")
    connection.execute("DROP INDEX IF EXISTS intentions_open")
    for statement in SCHEMA.split(";"):
        if statement.strip():
            connection.execute(statement)
    connection.execute(OWNER_NAME)
    connection.execute(KEEP_KEYS)
    for copy in (COPY_CONVERSATIONS, COPY_TURNS, COPY_CORRECTIONS, COPY_INTENTIONS):
        connection.execute(copy)
    for copy in (COPY_NOTICES, COPY_TOLD, TELL_WAITING):
        connection.execute(copy)
    for table in REBUILT:
        _check(connection, table, _count(connection, f"{table}_19"))
    _check(connection, "corrections", connection.execute(TURN_CORRECTIONS).fetchone()[0])
    _check(connection, "notices", connection.execute(NOTICE_KEYS).fetchone()[0])
    _write_lexicon(connection, data_dir)
    _drop_the_rest(connection)


def _count(connection: sqlite3.Connection, table: str) -> int:
    return connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def _check(connection: sqlite3.Connection, table: str, expected: int) -> None:
    found = _count(connection, table)
    if found != expected:
        raise MigrationError(table, expected, found)


def _drop_the_rest(connection: sqlite3.Connection) -> None:
    # A `vec0` table needs its extension to drop, so its schema row is removed by hand and its
    # shadow tables then drop as ordinary ones.
    connection.execute("PRAGMA writable_schema = ON")
    connection.executemany(
        "DELETE FROM sqlite_master WHERE type = 'table' AND name = ? "
        "AND sql LIKE 'CREATE VIRTUAL TABLE%'",
        [(name,) for name in VECTOR_TABLES],
    )
    connection.execute("PRAGMA writable_schema = RESET")
    for virtual in (True, False):
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND (sql LIKE 'CREATE VIRTUAL TABLE%') = ?",
            (virtual,),
        ).fetchall()
        for row in rows:
            if row[0] not in KEPT:
                connection.execute(f'DROP TABLE IF EXISTS "{row[0]}"')


def _write_lexicon(connection: sqlite3.Connection, data_dir: Path) -> None:
    """Writes the active terms, with their active and blocked aliases, and the known spellings.

    Of two active aliases with one spelling key, the one later in the alias order wins, and a
    blocked spelling is no alias, as the matcher reads them. A file already there is kept beside
    the new one under a dated name.
    """
    terms = connection.execute(
        "SELECT term_id, term, kind, state FROM lexicon_terms "
        "WHERE person_id = 'shared' AND state != 'retired' ORDER BY term, rowid"
    ).fetchall()
    rows = connection.execute(
        "SELECT term_id, alias, state FROM lexicon_aliases "
        "WHERE person_id = 'owner' AND state IN ('active', 'blocked') ORDER BY alias, rowid"
    ).fetchall()
    live = {term_id for term_id, _, _, _ in terms}
    held = {_key(alias) for _, alias, state in rows if state == "blocked"}
    winners = {
        _key(alias): term_id
        for term_id, alias, state in rows
        if state == "active" and term_id in live and _key(alias) not in held
    }
    aliases: dict[str, list[str]] = {}
    blocked: dict[str, list[str]] = {}
    orphans: list[str] = []
    for term_id, alias, state in rows:
        if state == "active" and winners.get(_key(alias)) == term_id:
            aliases.setdefault(term_id, []).append(alias)
        elif state == "blocked" and term_id in live:
            blocked.setdefault(term_id, []).append(alias)
        elif state == "blocked":
            orphans.append(alias)
    entries = []
    for term_id, term, kind, state in terms:
        if state == "active" or term_id in aliases or term_id in blocked:
            entry = {"term": term, "kind": kind}
            if term_id in aliases:
                entry["aliases"] = list(dict.fromkeys(aliases[term_id]))
            if term_id in blocked:
                entry["blocked"] = blocked[term_id]
            entries.append(entry)
    active = {_key(term) for _, term, _, state in terms if state == "active"}
    known = [term for _, term, _, state in terms if state == "known" and _key(term) not in active]
    rows = yaml.safe_dump(entries, allow_unicode=True, sort_keys=False) if entries else ""
    _replace(data_dir / LEXICON_FILE, LEXICON_HEADER + rows)
    _replace(data_dir / KNOWN_FILE, "".join(f"{spelling}\n" for spelling in [*known, *orphans]))


def _key(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if c.isalpha()).lower()


def _replace(path: Path, text: str) -> None:
    """Writes `text` to `path`; other contents found there move to `<stem>-<UTC><suffix>`."""
    if path.is_file() and path.read_bytes() != text.encode():
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        aside = path.with_name(f"{path.stem}-{stamp}{path.suffix}")
        number = 1
        while aside.exists():
            number += 1
            aside = path.with_name(f"{path.stem}-{stamp}-{number}{path.suffix}")
        os.replace(path, aside)
    partial = path.with_name(f".{path.name}.partial")
    with open(partial, "w") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, path)
