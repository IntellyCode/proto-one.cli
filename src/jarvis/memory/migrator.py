import sqlite3
import time
from pathlib import Path

import yaml
from loguru import logger

from jarvis.memory.migration_error import MigrationError

SCHEMA_VERSION = 7

SNAPSHOT_NAME = "jarvis-v{version}-%Y%m%dT%H%M%SZ.db"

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

RETIRED_TABLES = frozenset({"links"})

ADDED_COLUMNS_V2 = [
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

ADDED_COLUMNS_V3 = [
    ("turns", "person_id TEXT"),
    ("turns", "addressee_id TEXT"),
    ("memories", "speaker_id TEXT"),
    ("memories", "subject_id TEXT"),
    (
        "memories",
        "visibility TEXT NOT NULL DEFAULT 'shared' CHECK (visibility IN ('private','shared'))",
    ),
    ("memories", "core_rank INTEGER"),
]

PEOPLE_TABLES_V3 = [
    """CREATE TABLE persons (
  person_id TEXT PRIMARY KEY, name TEXT, guest_number INTEGER UNIQUE,
  created_ts REAL NOT NULL, last_spoken_ts REAL
)""",
    """CREATE TABLE person_names (
  person_id TEXT NOT NULL REFERENCES persons(person_id) ON DELETE CASCADE, name TEXT NOT NULL,
  created_ts REAL NOT NULL, PRIMARY KEY (person_id, name)
)""",
    """CREATE TABLE voice_profiles (
  person_id TEXT PRIMARY KEY REFERENCES persons(person_id) ON DELETE CASCADE,
  centroid TEXT NOT NULL, embeddings TEXT NOT NULL, n_updates INTEGER NOT NULL,
  updated_ts REAL NOT NULL
)""",
]

OWNED_ROWS_V3 = [
    "UPDATE turns SET person_id = 'owner' WHERE speaker = 'user'",
    "UPDATE turns SET addressee_id = 'owner' WHERE speaker = 'assistant'",
    "UPDATE memories SET speaker_id = 'owner', visibility = 'shared'",
]

CORRECTIONS_TABLE_V4 = """CREATE TABLE speaker_corrections (
  segment_id TEXT PRIMARY KEY, start_ts REAL NOT NULL, end_ts REAL NOT NULL,
  attributed_id TEXT REFERENCES persons(person_id) ON DELETE SET NULL,
  corrected_id TEXT NOT NULL REFERENCES persons(person_id) ON DELETE CASCADE,
  turn_id TEXT NOT NULL, ts REAL NOT NULL, score REAL, embedding TEXT NOT NULL, applied_ts REAL
)"""

THOUGHTS_TABLE_V6 = """CREATE TABLE thoughts (
  thought_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
  level TEXT NOT NULL CHECK (level IN ('second','background')),
  text TEXT NOT NULL, grounds TEXT, as_of_turn_id TEXT NOT NULL,
  fate TEXT NOT NULL CHECK (fate IN ('queued','voiced','declined','absorbed','expired')),
  created_ts REAL NOT NULL, fate_ts REAL, voiced_turn_id TEXT,
  outcome TEXT CHECK (outcome IN ('welcomed','taken_up','waved_off','rejected','unclear')),
  target TEXT CHECK (target IN ('content','relevance','timing','wording','fidelity','unclear'))
)"""

ADDED_COLUMNS_V6 = [("worker_tasks", "started_by TEXT NOT NULL DEFAULT 'quick'")]

THOUGHTS_INDEX_V6 ="CREATE INDEX thoughts_conv_ts ON thoughts(conversation_id, created_ts)"

TURNS_TABLE_V7 = """CREATE TABLE turns_v7 (
  turn_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
  speaker TEXT NOT NULL CHECK (speaker IN ('user','assistant')),
  channel TEXT NOT NULL CHECK (channel IN ('voice','text')),
  t_start REAL NOT NULL, t_end REAL NOT NULL, text TEXT NOT NULL,
  was_interrupted INTEGER NOT NULL DEFAULT 0, interrupted_at_fraction REAL,
  latency_to_first_audio_ms REAL, stt_mean_confidence REAL,
  end_of_turn_mode TEXT CHECK (end_of_turn_mode IN
    ('confident','gaze_commit','late_commit','hold_expired','text','proactive','barge_in','repair')),
  bridge_source TEXT CHECK (bridge_source IN ('clip_bank','none')),
  bridge_text TEXT, task_id TEXT,
  user_valence REAL, user_arousal REAL, affect_conf REAL,
  injected_ids TEXT NOT NULL DEFAULT '[]',
  created_ts REAL NOT NULL,
  utterance_id TEXT, raw_text TEXT, person_id TEXT, addressee_id TEXT
)"""

TURN_COLUMNS = (
    "turn_id, conversation_id, speaker, channel, t_start, t_end, text, was_interrupted, "
    "interrupted_at_fraction, latency_to_first_audio_ms, stt_mean_confidence, end_of_turn_mode, "
    "bridge_source, bridge_text, task_id, user_valence, user_arousal, affect_conf, injected_ids, "
    "created_ts, utterance_id, raw_text, person_id, addressee_id"
)

COPY_TURNS = (
    f"INSERT INTO turns_v7 (rowid, {TURN_COLUMNS}) SELECT rowid, "
    "turn_id, conversation_id, speaker, channel, t_start, t_end, text, was_interrupted, "
    "interrupted_at_fraction, latency_to_first_audio_ms, stt_mean_confidence, end_of_turn_mode, "
    "CASE WHEN bridge_source = 'haiku_speculative' THEN 'none' ELSE bridge_source END, "
    "bridge_text, task_id, user_valence, user_arousal, affect_conf, injected_ids, created_ts, "
    "utterance_id, raw_text, person_id, addressee_id FROM turns"
)

TURNS_INDEX_V7 = "CREATE INDEX turns_conv_ts ON turns(conversation_id, t_start)"

OWNER_NAME_V5 = (
    "INSERT INTO persons (person_id, name, created_ts) VALUES ('owner', :name, :created_ts) "
    "ON CONFLICT (person_id) DO UPDATE SET name = COALESCE(persons.name, excluded.name)"
)

LEGACY_CONFIGS = ("local.yaml", "jarvis.yaml")


class Migrator:
    """Migrates a version-1 to version-6 database to schema version 7 on the db thread.

    A database at `user_version` 0 with a `memories` table is a version-1 database. A migration
    first copies the database to `<backups_dir>/jarvis-v<version>-<UTC>.db` through the SQLite
    backup API and checks every table's row count in the copy. Then, in one transaction, a
    version-1 database rebuilds `memories` with the version-2 kind CHECK by the table-rebuild
    procedure of sqlite.org/lang_altertable.html section 7, keeping every rowid, drops the retired
    `links` table and adds the version-2 columns; a version-1 or version-2 database then gains
    the version-3 person columns and the `persons`, `person_names` and `voice_profiles` tables,
    its user turns become the owner's, its assistant turns answer the owner, and its memories are
    the owner's with visibility `shared`; a version-1 to version-3 database gains the version-4
    `speaker_corrections` table; at version 5, the owner `owner` takes the `owner.name` of the
    raw YAML of `<config_dir>/local.yaml`, else of `<config_dir>/jarvis.yaml`, when the owner is
    unnamed and either file holds the key; a version-1 to version-5 database gains the version-6
    `thoughts` table and its index; a version-1 to version-6 database rebuilds `turns` with the
    version-7 CHECKs, every row and rowid kept; every table keeps its row count, and `user_version`
    becomes 7. A fresh database starts at version 7 with its owner unnamed.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        path: Path,
        backups_dir: Path,
        config_dir: Path | None,
    ):
        self._connection = connection
        self._path = path
        self._backups_dir = backups_dir
        self._config_dir = config_dir

    def run(self):
        """Migrates a version-1 to version-6 database and leaves a fresh or current one as it is.

        The schema changes and `PRAGMA user_version = 7` commit in one transaction.

        Raises:
            MigrationError: A row count of the snapshot or of the migrated database differs from
                the source's, the rebuilt database holds a foreign-key violation, or the FTS5
                `integrity-check` of `memory_fts` or `turn_fts` fails, with the
                `sqlite3.DatabaseError` as its cause. The transaction rolls back, the database keeps
                its version and the snapshot stays in place.
        """
        version = self._connection.execute("PRAGMA user_version").fetchone()[0]
        memories = self._connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'memories'"
        ).fetchone()
        if version == SCHEMA_VERSION or memories is None:
            return
        source = _counts(self._connection)
        snapshot = self._snapshot(max(version, 1), source)
        self._migrate(version, source)
        logger.info(
            "Migrated {} to schema version {}; snapshot {}", self._path, SCHEMA_VERSION, snapshot
        )

    def _snapshot(self, version: int, source: dict[str, int]) -> Path:
        self._backups_dir.mkdir(parents=True, exist_ok=True)
        name = time.strftime(SNAPSHOT_NAME.format(version=version), time.gmtime())
        path = self._backups_dir / name
        target = sqlite3.connect(path)
        try:
            self._connection.backup(target)
            copied = _counts(target)
        finally:
            target.close()
        for table, n in source.items():
            if copied.get(table) != n:
                raise MigrationError(table, n, copied.get(table, 0))
        logger.info("Snapshot {} holds {} tables with equal row counts", path, len(copied))
        return path

    def _migrate(self, version: int, source: dict[str, int]):
        connection = self._connection
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN")
        try:
            if version == 0:
                _rebuild(connection)
            if version < 3:
                for table, column in ADDED_COLUMNS_V3:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
                for statement in PEOPLE_TABLES_V3 + OWNED_ROWS_V3:
                    connection.execute(statement)
            if version < 4:
                connection.execute(CORRECTIONS_TABLE_V4)
            if version < 6:
                connection.execute(THOUGHTS_TABLE_V6)
                connection.execute(THOUGHTS_INDEX_V6)
                for table, column in ADDED_COLUMNS_V6:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
            if version < 7:
                _rebuild_turns(connection)
            name = None if self._config_dir is None else legacy_owner(self._config_dir)
            if name is not None:
                connection.execute(OWNER_NAME_V5, {"name": name, "created_ts": time.time()})
                logger.info("The owner takes the configured name {}", name)
            migrated = _counts(connection)
            for table, n in source.items():
                if table not in RETIRED_TABLES and migrated.get(table) != n:
                    raise MigrationError(table, n, migrated.get(table, 0))
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")


def legacy_owner(config_dir: Path) -> str | None:
    """Returns `owner.name` of `config_dir`'s `local.yaml`, else of its `jarvis.yaml`, or None."""
    for name in LEGACY_CONFIGS:
        path = config_dir / name
        if path.exists():
            owner = (yaml.safe_load(path.read_text()) or {}).get("owner") or {}
            if owner.get("name"):
                return owner["name"]
    return None


def _rebuild(connection: sqlite3.Connection):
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
    for table, column in ADDED_COLUMNS_V2:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")


def _rebuild_turns(connection: sqlite3.Connection):
    connection.execute(TURNS_TABLE_V7)
    connection.execute(COPY_TURNS)
    source = _count(connection, "turns")
    copied = _count(connection, "turns_v7")
    if copied != source:
        raise MigrationError("turns", source, copied)
    connection.execute("DROP TABLE turns")
    connection.execute("ALTER TABLE turns_v7 RENAME TO turns")
    connection.execute(TURNS_INDEX_V7)
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise MigrationError(violations[0][0], 0, len(violations))
    try:
        connection.execute(
            "INSERT INTO turn_fts (turn_fts, rank) VALUES ('integrity-check', 1)"
        )
    except sqlite3.DatabaseError as error:
        raise MigrationError("turn_fts", 0, 1) from error


def _count(connection: sqlite3.Connection, table: str) -> int:
    return connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def _counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "AND sql NOT LIKE 'CREATE VIRTUAL TABLE%'"
    ).fetchall()
    return {name: _count(connection, name) for (name,) in names}
