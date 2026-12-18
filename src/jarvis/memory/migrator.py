import os
import sqlite3
import time
from pathlib import Path

import yaml
from loguru import logger

from jarvis.memory.migration_error import MigrationError

SCHEMA_VERSION = 19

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

THOUGHTS_INDEX_V6 = "CREATE INDEX thoughts_conv_ts ON thoughts(conversation_id, created_ts)"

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

WORKER_TASKS_V8 = """CREATE TABLE worker_tasks_v8 (
  task_id TEXT PRIMARY KEY, conversation_id TEXT, origin_turn_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('answer','research','code','write')), question TEXT NOT NULL,
  effort TEXT NOT NULL CHECK (effort IN ('low','medium','high')),
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed','cancelled')),
  created_ts REAL NOT NULL, started_ts REAL, finished_ts REAL,
  speech TEXT, detail TEXT, sources TEXT NOT NULL DEFAULT '[]', cost_usd REAL, error TEXT,
  injected_ids TEXT NOT NULL DEFAULT '[]',
  gisted_ts REAL,
  started_by TEXT NOT NULL DEFAULT 'quick',
  said TEXT NOT NULL DEFAULT '', done_when TEXT NOT NULL DEFAULT '', cwd TEXT,
  writes TEXT NOT NULL DEFAULT '[]',
  deliver TEXT NOT NULL DEFAULT 'now' CHECK (deliver IN ('now','on_ask')),
  session_id TEXT, round INTEGER NOT NULL DEFAULT 1,
  evidence TEXT NOT NULL DEFAULT '[]', evidence_note TEXT,
  evidence_misses TEXT NOT NULL DEFAULT '[]', places TEXT NOT NULL DEFAULT '[]',
  held INTEGER NOT NULL DEFAULT 0
)"""

WORKER_TASK_COLUMNS_V7 = (
    "task_id, conversation_id, origin_turn_id, kind, question, effort, status, created_ts, "
    "started_ts, finished_ts, speech, detail, sources, cost_usd, error, injected_ids, "
    "gisted_ts, started_by"
)

COPY_WORKER_TASKS = (
    f"INSERT INTO worker_tasks_v8 (rowid, {WORKER_TASK_COLUMNS_V7}) SELECT rowid, "
    f"{WORKER_TASK_COLUMNS_V7} FROM worker_tasks"
)

WORKER_TASKS_V15 = """CREATE TABLE worker_tasks_v15 (
  task_id TEXT PRIMARY KEY, conversation_id TEXT, origin_turn_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('answer','research','code','write')), question TEXT NOT NULL,
  effort TEXT NOT NULL CHECK (effort IN ('low','medium','high')),
  status TEXT NOT NULL CHECK (status IN
    ('queued','running','waiting','done','failed','cancelled')),
  created_ts REAL NOT NULL, started_ts REAL, finished_ts REAL,
  speech TEXT, detail TEXT, sources TEXT NOT NULL DEFAULT '[]', cost_usd REAL, error TEXT,
  injected_ids TEXT NOT NULL DEFAULT '[]',
  gisted_ts REAL,
  started_by TEXT NOT NULL DEFAULT 'quick',
  said TEXT NOT NULL DEFAULT '', done_when TEXT NOT NULL DEFAULT '', cwd TEXT,
  writes TEXT NOT NULL DEFAULT '[]',
  deliver TEXT NOT NULL DEFAULT 'now' CHECK (deliver IN ('now','on_ask')),
  session_id TEXT, round INTEGER NOT NULL DEFAULT 1,
  evidence TEXT NOT NULL DEFAULT '[]', evidence_note TEXT,
  evidence_misses TEXT NOT NULL DEFAULT '[]', places TEXT NOT NULL DEFAULT '[]',
  held INTEGER NOT NULL DEFAULT 0, model TEXT,
  owner_started INTEGER NOT NULL DEFAULT 0,
  screen INTEGER NOT NULL DEFAULT 0,
  worker_type TEXT,
  persistent INTEGER NOT NULL DEFAULT 0
)"""

WORKER_TASK_COLUMNS_V14 = (
    "task_id, conversation_id, origin_turn_id, kind, question, effort, status, created_ts, "
    "started_ts, finished_ts, speech, detail, sources, cost_usd, error, injected_ids, "
    "gisted_ts, started_by, said, done_when, cwd, writes, deliver, session_id, round, "
    "evidence, evidence_note, evidence_misses, places, held, model, owner_started, screen, "
    "worker_type"
)

COPY_WORKER_TASKS_V15 = (
    f"INSERT INTO worker_tasks_v15 (rowid, {WORKER_TASK_COLUMNS_V14}) SELECT rowid, "
    f"{WORKER_TASK_COLUMNS_V14} FROM worker_tasks"
)

PLACES_TABLE_V8 = """CREATE TABLE IF NOT EXISTS places (
  path TEXT PRIMARY KEY, what TEXT NOT NULL, vector BLOB,
  last_used_ts REAL NOT NULL, uses INTEGER NOT NULL DEFAULT 0, created_ts REAL NOT NULL,
  stale_ts REAL
)"""

INTENTIONS_TABLE_V8 = """CREATE TABLE IF NOT EXISTS intentions (
  intention_id TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'say' CHECK (kind IN ('say','check')),
  text TEXT NOT NULL,
  trigger TEXT NOT NULL CHECK (trigger IN ('clock','cue','both')),
  due_ts REAL, cue TEXT,
  status TEXT NOT NULL CHECK (status IN ('open','done','dropped')),
  created_ts REAL NOT NULL, done_ts REAL, turn_id TEXT
)"""

INTENTIONS_INDEX_V8 = "CREATE INDEX IF NOT EXISTS intentions_open ON intentions(status, due_ts)"

ADDED_COLUMNS_V9 = [("turns", "off_record INTEGER NOT NULL DEFAULT 0")]

INTENTIONS_V9 = """CREATE TABLE intentions_v9 (
  intention_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL DEFAULT 'say' CHECK (kind IN ('say','check','night')),
  text TEXT NOT NULL,
  trigger TEXT NOT NULL CHECK (trigger IN ('clock','cue','both','night')),
  due_ts REAL, cue TEXT,
  status TEXT NOT NULL CHECK (status IN ('open','done','dropped')),
  created_ts REAL NOT NULL, done_ts REAL, turn_id TEXT, task_id TEXT
)"""

COPY_INTENTIONS = (
    "INSERT INTO intentions_v9 (rowid, intention_id, kind, text, trigger, due_ts, cue, status, "
    "created_ts, done_ts, turn_id) SELECT rowid, intention_id, kind, text, trigger, due_ts, cue, "
    "status, created_ts, done_ts, turn_id FROM intentions"
)

INTENTIONS_V11 = """CREATE TABLE intentions_v11 (
  intention_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL DEFAULT 'say' CHECK (kind IN ('say','check','night','curiosity')),
  text TEXT NOT NULL,
  trigger TEXT NOT NULL CHECK (trigger IN ('clock','cue','both','night','curiosity')),
  due_ts REAL, cue TEXT,
  status TEXT NOT NULL CHECK (status IN ('open','done','dropped')),
  created_ts REAL NOT NULL, done_ts REAL, turn_id TEXT, task_id TEXT
)"""

COPY_INTENTIONS_V11 = (
    "INSERT INTO intentions_v11 (rowid, intention_id, kind, text, trigger, due_ts, cue, status, "
    "created_ts, done_ts, turn_id, task_id) SELECT rowid, intention_id, kind, text, trigger, "
    "due_ts, cue, status, created_ts, done_ts, turn_id, task_id FROM intentions"
)

BRIEFINGS_TABLE_V9 = """CREATE TABLE IF NOT EXISTS briefings (
  day TEXT PRIMARY KEY, text TEXT NOT NULL, created_ts REAL NOT NULL,
  offered_ts REAL, read_ts REAL
)"""

WAITING_FINDINGS_TABLE_V9 = """CREATE TABLE IF NOT EXISTS waiting_findings (
  finding_id TEXT PRIMARY KEY,
  source TEXT NOT NULL CHECK (source IN ('heartbeat','thought')),
  source_ref TEXT NOT NULL, text TEXT NOT NULL, vector BLOB NOT NULL,
  created_ts REAL NOT NULL, expires_ts REAL NOT NULL,
  surfaced_ts REAL, surfaced_conversation_id TEXT
)"""

WAITING_FINDINGS_INDEX_V9 = (
    "CREATE INDEX IF NOT EXISTS waiting_findings_open ON waiting_findings(surfaced_ts, expires_ts)"
)

OWNER_NAME_V5 = (
    "INSERT INTO persons (person_id, name, created_ts) VALUES ('owner', :name, :created_ts) "
    "ON CONFLICT (person_id) DO UPDATE SET name = COALESCE(persons.name, excluded.name)"
)

ADDED_COLUMNS_V16 = [
    ("conversations", "ingest_attempts INTEGER NOT NULL DEFAULT 0"),
    ("conversations", "ingest_retry_ts REAL"),
    ("conversations", "ingest_parked_ts REAL"),
    ("conversations", "capture_attempts INTEGER NOT NULL DEFAULT 0"),
    ("conversations", "capture_retry_ts REAL"),
    ("conversations", "capture_parked_ts REAL"),
]

ADDED_COLUMNS_V17 = [("worker_tasks", "skills TEXT NOT NULL DEFAULT '[]'")]

ADDED_COLUMNS_V19 = [
    ("turns", "source TEXT NOT NULL DEFAULT 'system1'"),
    ("turns", "opener_text TEXT"),
]

EXCHANGE_SUMMARIES_TABLE_V18 = """CREATE TABLE IF NOT EXISTS exchange_summaries (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT NOT NULL, conversation_id TEXT, ts REAL,
  summary TEXT
)"""

LEGACY_CONFIGS = ("local.yaml", "jarvis.yaml")


class Migrator:
    """Migrates a version-1 to version-18 database to schema version 19 on the db thread.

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
    version-7 CHECKs, every row and rowid kept; a version-1 to version-7 database rebuilds
    `worker_tasks` with the version-8 columns and kind CHECK, every row and rowid kept, and gains
    the `places` and `intentions` tables and the `intentions_open` index; a version-1 to
    version-8 database gains the version-9 `off_record` column on `turns` and rebuilds
    `intentions` with the `night` kind and trigger and the `task_id`, every row and rowid kept,
    and gains the `briefings` and `waiting_findings` tables and the `waiting_findings_open`
    index; a version-1 to version-9 database gains the version-10 `model` column on
    `worker_tasks`; a version-1 to version-10 database rebuilds `intentions` with the
    `curiosity` kind and trigger, every row and rowid kept; a version-1 to version-11 database
    gains the version-12 `owner_started` column on `worker_tasks`; a version-1 to version-12
    database gains the version-13 `screen` column on `worker_tasks`; a version-1 to version-13
    database gains the version-14 `worker_type` column on `worker_tasks`; a version-1 to
    version-14 database rebuilds `worker_tasks` with the version-15 `waiting` status and
    `persistent` column, every row and rowid kept; a version-1 to version-15 database gains the
    version-16 retry columns of the ingest and capture passes on `conversations`; every table
    keeps its row count; a version-1 to version-17 database gains the version-18
    `exchange_summaries` table; a version-1 to version-18 database gains the version-19 `source`
    and `opener_text` columns on `turns`, and `user_version` becomes 19. A fresh database starts
    at version 19 with its owner unnamed. The backups directory is created with mode 0o700 and
    each snapshot file with mode 0o600.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        path: Path,
        backups_dir: Path,
        config_dir: Path | None,
    ) -> None:
        self._connection = connection
        self._path = path
        self._backups_dir = backups_dir
        self._config_dir = config_dir

    def run(self) -> None:
        """Migrates a version-1 to version-18 database to schema version 19.

        A fresh or current database stays as it is. The schema changes, including the worker's
        model, `owner_started`, `screen` and `worker_type` on `worker_tasks`, its `persistent`
        column and `waiting` status, the retry columns on `conversations`, the `skills` column
        on `worker_tasks`, the `exchange_summaries` table, the `source` and `opener_text` columns on
        `turns`, and `PRAGMA user_version = 19` commit
        in one transaction.

        Raises:
            MigrationError: A row count of the snapshot or of the migrated database differs from
                the source's, the rebuilt database holds a foreign-key violation, or the FTS5
                `integrity-check` of `memory_fts` or `turn_fts` fails, with the
                `sqlite3.DatabaseError` as its cause. The transaction rolls back, the database keeps
                its version and the snapshot stays in place.
            RuntimeError: The database is at a version above `SCHEMA_VERSION`; it stays untouched.
        """
        version = self._connection.execute("PRAGMA user_version").fetchone()[0]
        memories = self._connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'memories'"
        ).fetchone()
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"{self._path} is at schema version {version}, above {SCHEMA_VERSION}"
            )
        if version == SCHEMA_VERSION or memories is None:
            return
        source = _counts(self._connection)
        snapshot = self._snapshot(max(version, 1), source)
        self._migrate(version, source)
        logger.info(
            "Migrated {} to schema version {}; snapshot {}", self._path, SCHEMA_VERSION, snapshot
        )

    def _snapshot(self, version: int, source: dict[str, int]) -> Path:
        self._backups_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = time.strftime(SNAPSHOT_NAME.format(version=version), time.gmtime())
        path = self._backups_dir / name
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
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

    def _migrate(self, version: int, source: dict[str, int]) -> None:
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
            if version < 8:
                _rebuild_worker_tasks(connection)
                connection.execute(PLACES_TABLE_V8)
                connection.execute(INTENTIONS_TABLE_V8)
                connection.execute(INTENTIONS_INDEX_V8)
            if version < 9:
                for table, column in ADDED_COLUMNS_V9:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
                _rebuild_intentions(connection, INTENTIONS_V9, COPY_INTENTIONS, "intentions_v9")
                connection.execute(BRIEFINGS_TABLE_V9)
                connection.execute(WAITING_FINDINGS_TABLE_V9)
                connection.execute(WAITING_FINDINGS_INDEX_V9)
            if version < 10:
                connection.execute("ALTER TABLE worker_tasks ADD COLUMN model TEXT")
            if version < 11:
                _rebuild_intentions(
                    connection, INTENTIONS_V11, COPY_INTENTIONS_V11, "intentions_v11"
                )
            if version < 12:
                connection.execute(
                    "ALTER TABLE worker_tasks ADD COLUMN owner_started INTEGER NOT NULL DEFAULT 0"
                )
            if version < 13:
                connection.execute(
                    "ALTER TABLE worker_tasks ADD COLUMN screen INTEGER NOT NULL DEFAULT 0"
                )
            if version < 14:
                connection.execute("ALTER TABLE worker_tasks ADD COLUMN worker_type TEXT")
            if version < 15:
                _rebuild_worker_tasks_v15(connection)
            if version < 16:
                for table, column in ADDED_COLUMNS_V16:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
            if version < 17:
                for table, column in ADDED_COLUMNS_V17:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
            if version < 18:
                connection.execute(EXCHANGE_SUMMARIES_TABLE_V18)
            if version < 19:
                for table, column in ADDED_COLUMNS_V19:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
                connection.execute("UPDATE turns SET source = 'owner' WHERE speaker = 'user'")
            name = None if self._config_dir is None else legacy_owner(self._config_dir)
            if name is not None:
                connection.execute(OWNER_NAME_V5, {"name": name, "created_ts": time.time()})
                logger.debug("The owner takes the configured name {}", name)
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


def _rebuild(connection: sqlite3.Connection) -> None:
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


def _rebuild_turns(connection: sqlite3.Connection) -> None:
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
        connection.execute("INSERT INTO turn_fts (turn_fts, rank) VALUES ('integrity-check', 1)")
    except sqlite3.DatabaseError as error:
        raise MigrationError("turn_fts", 0, 1) from error


def _rebuild_worker_tasks(connection: sqlite3.Connection) -> None:
    connection.execute(WORKER_TASKS_V8)
    connection.execute(COPY_WORKER_TASKS)
    source = _count(connection, "worker_tasks")
    copied = _count(connection, "worker_tasks_v8")
    if copied != source:
        raise MigrationError("worker_tasks", source, copied)
    connection.execute("DROP TABLE worker_tasks")
    connection.execute("ALTER TABLE worker_tasks_v8 RENAME TO worker_tasks")
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise MigrationError(violations[0][0], 0, len(violations))


def _rebuild_worker_tasks_v15(connection: sqlite3.Connection) -> None:
    connection.execute(WORKER_TASKS_V15)
    connection.execute(COPY_WORKER_TASKS_V15)
    source = _count(connection, "worker_tasks")
    copied = _count(connection, "worker_tasks_v15")
    if copied != source:
        raise MigrationError("worker_tasks", source, copied)
    connection.execute("DROP TABLE worker_tasks")
    connection.execute("ALTER TABLE worker_tasks_v15 RENAME TO worker_tasks")
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise MigrationError(violations[0][0], 0, len(violations))


def _rebuild_intentions(connection: sqlite3.Connection, create: str, copy: str, table: str) -> None:
    connection.execute(create)
    connection.execute(copy)
    source = _count(connection, "intentions")
    copied = _count(connection, table)
    if copied != source:
        raise MigrationError("intentions", source, copied)
    connection.execute("DROP TABLE intentions")
    connection.execute(f"ALTER TABLE {table} RENAME TO intentions")
    connection.execute(INTENTIONS_INDEX_V8)
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise MigrationError(violations[0][0], 0, len(violations))


def _count(connection: sqlite3.Connection, table: str) -> int:
    return connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def _counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "AND sql NOT LIKE 'CREATE VIRTUAL TABLE%'"
    ).fetchall()
    return {name: _count(connection, name) for (name,) in names}
