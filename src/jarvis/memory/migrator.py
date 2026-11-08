import sqlite3
import time
from pathlib import Path

from loguru import logger

from jarvis.memory.migration_error import MigrationError

SNAPSHOT_NAME = "jarvis-v1-%Y%m%dT%H%M%SZ.db"

MEMORIES_V2 = """CREATE TABLE memories_v2 (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('episode','fact','preference','reflection','lesson','stance',
                                     'procedure','anticipation','sleep_log','gist','note')),
  text TEXT NOT NULL, attrs TEXT NOT NULL DEFAULT '{}',
  importance REAL NOT NULL, strength REAL NOT NULL DEFAULT 1.0,
  access_count INTEGER NOT NULL DEFAULT 0, last_accessed_ts REAL NOT NULL, created_ts REAL NOT NULL,
  valid_from REAL, valid_to REAL, supersedes_id TEXT REFERENCES memories(id),
  confidence REAL NOT NULL DEFAULT 0.7,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  source_turn_ids TEXT NOT NULL DEFAULT '[]', scope TEXT, author TEXT NOT NULL, run_id TEXT
)"""

MEMORY_COLUMNS = (
    "id, kind, text, attrs, importance, strength, access_count, last_accessed_ts, created_ts, "
    "valid_from, valid_to, supersedes_id, confidence, status, source_turn_ids, scope, author, "
    "run_id"
)

COPY_MEMORIES = (
    f"INSERT INTO memories_v2 (rowid, {MEMORY_COLUMNS}) SELECT rowid, {MEMORY_COLUMNS} "
    "FROM memories"
)

MEMORIES_INDEX = "CREATE INDEX memories_kind_status_ts ON memories(kind, status, created_ts)"

ADDED_COLUMNS = [
    ("turns", "utterance_id TEXT"),
    ("turns", "raw_text TEXT"),
    ("pauses", "mode TEXT NOT NULL DEFAULT 'normal'"),
    ("pauses", "rule_version TEXT NOT NULL DEFAULT 'fusion-1'"),
    ("pauses", "audio_path TEXT"),
    ("pauses", "censored INTEGER NOT NULL DEFAULT 0"),
    ("heartbeat_log", "gist TEXT"),
    ("heartbeat_log", "gist_ingested INTEGER NOT NULL DEFAULT 0"),
    ("heartbeat_log", "prediction_id TEXT"),
    ("heartbeat_log", "appraisal_id TEXT"),
    ("worker_tasks", "gisted_ts REAL"),
]


class Migrator:
    """Migrates a version-1 database to schema version 2 on the db thread, snapshot first.

    A database at `user_version` 0 with a `memories` table is a version-1 database. Its migration
    copies the database to `<backups_dir>/jarvis-v1-<UTC>.db` through the SQLite backup API and
    checks every table's row count in the copy, then rebuilds `memories` with the version-2 kind
    CHECK by the table-rebuild procedure of sqlite.org/lang_altertable.html section 7, keeping
    every rowid, drops the retired `links` table, adds the version-2 columns and sets
    `user_version` to 2, all in one transaction.
    """

    def __init__(self, connection: sqlite3.Connection, path: Path, backups_dir: Path):
        self._connection = connection
        self._path = path
        self._backups_dir = backups_dir

    def run(self):
        """Migrates a version-1 database and leaves a fresh or version-2 database as it is.

        The schema changes and `PRAGMA user_version = 2` commit in one transaction.

        Raises:
            MigrationError: A row count of the snapshot or the rebuilt `memories` differs from the
                source's, the rebuilt database holds a foreign-key violation, or the FTS5
                `integrity-check` of `memory_fts` fails, with the `sqlite3.DatabaseError` as its
                cause. The transaction rolls back, the database stays at version 1 and the
                snapshot stays in place.
        """
        version = self._connection.execute("PRAGMA user_version").fetchone()[0]
        memories = self._connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'memories'"
        ).fetchone()
        if version != 0 or memories is None:
            return
        snapshot = self._snapshot()
        self._rebuild()
        logger.info("Migrated {} to schema version 2; snapshot {}", self._path, snapshot)

    def _snapshot(self) -> Path:
        self._backups_dir.mkdir(parents=True, exist_ok=True)
        path = self._backups_dir / time.strftime(SNAPSHOT_NAME, time.gmtime())
        target = sqlite3.connect(path)
        try:
            self._connection.backup(target)
            copied = _counts(target)
        finally:
            target.close()
        for table, n in _counts(self._connection).items():
            if copied.get(table) != n:
                raise MigrationError(table, n, copied.get(table, 0))
        logger.info("Snapshot {} holds {} tables with equal row counts", path, len(copied))
        return path

    def _rebuild(self):
        connection = self._connection
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN")
        try:
            connection.execute(MEMORIES_V2)
            connection.execute(COPY_MEMORIES)
            source = _count(connection, "memories")
            copied = _count(connection, "memories_v2")
            if copied != source:
                raise MigrationError("memories", source, copied)
            connection.execute("DROP TABLE memories")
            connection.execute("DROP TABLE IF EXISTS links")
            connection.execute("ALTER TABLE memories_v2 RENAME TO memories")
            connection.execute(MEMORIES_INDEX)
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise MigrationError(violations[0][0], 0, len(violations))
            try:
                connection.execute(
                    "INSERT INTO memory_fts (memory_fts, rank) VALUES ('integrity-check', 1)"
                )
            except sqlite3.DatabaseError as error:
                raise MigrationError("memory_fts", 0, 1) from error
            for table, column in ADDED_COLUMNS:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
            connection.execute("PRAGMA user_version = 2")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")


def _count(connection: sqlite3.Connection, table: str) -> int:
    return connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def _counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "AND sql NOT LIKE 'CREATE VIRTUAL TABLE%'"
    ).fetchall()
    return {name: _count(connection, name) for (name,) in names}
