import hashlib
import re
import shutil
import sqlite3
import stat
from pathlib import Path

import pytest
import sqlite_vec

from jarvis.memory import database as database_module
from jarvis.memory.database import Database
from jarvis.memory.migrations import migrator as runner
from jarvis.memory.migrations import to_19 as migrator
from jarvis.memory.migrations.migration_error import MigrationError
from jarvis.memory.migrations.to_19 import SCHEMA


@pytest.fixture(autouse=True)
def version_19_runner(monkeypatch: pytest.MonkeyPatch):
    """The runner with the step to 19 as its last, and the version-19 schema for a new file."""
    monkeypatch.setattr(runner, "STEPS", runner.STEPS[:1])
    monkeypatch.setattr(runner, "SCHEMA_VERSION", 19)
    monkeypatch.setattr(runner, "SCHEMA", SCHEMA)


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.enable_load_extension(True)
    sqlite_vec.load(connection)
    return connection


def counts(path: Path) -> dict[str, int]:
    """Returns the row count of every stored table of the database at `path`."""
    connection = sqlite3.connect(path)
    names = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND sql NOT LIKE 'CREATE VIRTUAL TABLE%'"
    ).fetchall()
    result = {
        name: connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        for (name,) in names
    }
    connection.close()
    return result


def schema(path: Path) -> dict[str, str]:
    """Returns each schema object's SQL at `path`, in one canonical spelling.

    The `vec0` tables of old files are left out: the frozen schema creates none.
    """
    connection = sqlite3.connect(path)
    rows = connection.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")
    result = {
        name: re.sub(r"\s*([(),])\s*", r"\1", re.sub(r"\s+", " ", sql.replace('"', "")))
        for name, sql in rows
        if not name.startswith(("turn_vec", "memory_vec"))
    }
    connection.close()
    return result


def user_version(path: Path) -> int:
    connection = sqlite3.connect(path)
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    connection.close()
    return version


def drop_later_columns(connection: sqlite3.Connection):
    """Drops the version-16 retry columns of `conversations` and the version-17 `skills`."""
    for _, column in migrator.ADDED_COLUMNS_V16:
        connection.execute(f"ALTER TABLE conversations DROP COLUMN {column.split()[0]}")
    connection.execute("ALTER TABLE worker_tasks DROP COLUMN skills")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def open_and_close(path: Path, backups: Path):
    database = Database()
    try:
        await database.open(path, backups)
    finally:
        await database.close()


async def test_migration_keeps_every_row_and_rowid(tmp_path: Path, version_1_database: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    shutil.copy(version_1_database, path)
    before = counts(path)
    assert before["memories"] == 3
    database = Database()
    await database.open(path, backups)

    def state(connection: sqlite3.Connection):
        connection.execute("INSERT INTO memory_fts (memory_fts) VALUES ('integrity-check')")
        return (
            connection.execute("PRAGMA user_version").fetchone()[0],
            [tuple(row) for row in connection.execute("SELECT rowid, id FROM memories")],
            [
                row[0]
                for row in connection.execute(
                    "SELECT m.id FROM memory_fts JOIN memories m ON m.rowid = memory_fts.rowid "
                    "WHERE memory_fts MATCH 'berlin'"
                )
            ],
            connection.execute("PRAGMA foreign_key_check").fetchall(),
            connection.execute(
                "SELECT m.text FROM principle_revisions r JOIN memories m ON m.id = r.principle_id"
            ).fetchone()[0],
            tuple(connection.execute("SELECT mode, rule_version, censored FROM pauses").fetchone()),
        )

    assert await database.run(state) == (
        migrator.SCHEMA_VERSION,
        [(5, "M-1"), (9, "M-2"), (12, "M-3")],
        ["M-2"],
        [],
        "Keep answers brief.",
        ("normal", "fusion-1", 0),
    )
    await database.close()
    after = counts(path)
    assert {table: after[table] for table in before} == before
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v1-\d{8}T\d{6}Z\.db", snapshot.name)
    assert counts(snapshot) == before
    assert user_version(snapshot) == 0


async def test_migrated_schema_equals_a_fresh_version_2_schema(
    tmp_path: Path, version_1_database: Path
):
    migrated, fresh = tmp_path / "migrated.db", tmp_path / "fresh.db"
    shutil.copy(version_1_database, migrated)
    await open_and_close(migrated, tmp_path / "backups")
    await open_and_close(fresh, tmp_path / "backups")
    assert schema(migrated) == schema(fresh)


async def test_a_second_open_leaves_the_file_and_the_backups_unchanged(
    tmp_path: Path, version_1_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    shutil.copy(version_1_database, path)
    await open_and_close(path, backups)
    file, snapshots = digest(path), {entry.name: digest(entry) for entry in backups.iterdir()}
    await open_and_close(path, backups)
    assert digest(path) == file
    assert {entry.name: digest(entry) for entry in backups.iterdir()} == snapshots


async def test_a_count_mismatch_raises_and_leaves_the_database_at_version_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version_1_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    shutil.copy(version_1_database, path)
    before, tables = counts(path), schema(path)
    monkeypatch.setattr(migrator, "COPY_MEMORIES", migrator.COPY_MEMORIES + " WHERE rowid > 5")
    with pytest.raises(MigrationError, match="memories") as error:
        await open_and_close(path, backups)
    assert (error.value.table, error.value.expected, error.value.found) == ("memories", 3, 2)
    assert user_version(path) == 0
    assert counts(path) == before
    assert schema(path) == tables
    [snapshot] = backups.iterdir()
    assert counts(snapshot) == before


class CrashingCommit(sqlite3.Connection):
    """A connection whose `commit` raises before anything commits."""

    def commit(self):
        """Raises as a crash right before the commit would."""
        raise RuntimeError("crash before commit")


async def test_a_raise_before_commit_leaves_version_1_and_the_original_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version_1_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    shutil.copy(version_1_database, path)
    before, tables = counts(path), schema(path)
    connect = sqlite3.connect
    monkeypatch.setattr(
        database_module.sqlite3, "connect", lambda path: connect(path, factory=CrashingCommit)
    )
    with pytest.raises(RuntimeError, match="crash before commit"):
        await open_and_close(path, backups)
    monkeypatch.undo()
    assert user_version(path) == 0
    assert schema(path) == tables
    assert counts(path) == before


async def test_a_fresh_database_opens_at_version_16_without_a_snapshot(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION
    assert not backups.exists()


def people(path: Path) -> tuple[list[tuple], list[tuple]]:
    """Returns each turn's speaker, person and addressee, and each memory's person attributes."""
    connection = sqlite3.connect(path)
    turns = connection.execute(
        "SELECT turn_id, speaker, person_id, addressee_id FROM turns ORDER BY turn_id"
    ).fetchall()
    memories = connection.execute(
        "SELECT id, speaker_id, subject_id, visibility, core_rank FROM memories ORDER BY id"
    ).fetchall()
    connection.close()
    return turns, memories


async def test_a_version_2_database_migrates_to_version_16_as_the_owners_rows(
    tmp_path: Path, version_2_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    shutil.copy(version_2_database, path)
    before = counts(path)
    await open_and_close(path, backups)
    after = counts(path)
    assert {table: after[table] for table in before} == before
    assert user_version(path) == migrator.SCHEMA_VERSION
    assert people(path) == (
        [("T-1", "user", "owner", None), ("T-2", "assistant", None, "owner")],
        [
            ("M-1", "owner", None, "shared", None),
            ("M-2", "owner", None, "shared", None),
            ("M-3", "owner", None, "shared", None),
        ],
    )
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v2-\d{8}T\d{6}Z\.db", snapshot.name)
    assert counts(snapshot) == before
    assert user_version(snapshot) == 2


async def test_a_migrated_version_2_schema_equals_a_fresh_version_16_schema(
    tmp_path: Path, version_2_database: Path
):
    migrated, fresh = tmp_path / "migrated.db", tmp_path / "fresh.db"
    shutil.copy(version_2_database, migrated)
    await open_and_close(migrated, tmp_path / "backups")
    await open_and_close(fresh, tmp_path / "backups")
    assert schema(migrated) == schema(fresh)


async def version_4(template: Path, path: Path, backups: Path):
    """Builds a version-4 database whose owner is stored without a name."""
    shutil.copy(template, path)
    await open_and_close(path, backups)
    connection = sqlite3.connect(path)
    with connection:
        drop_later_columns(connection)
        connection.execute("DROP TABLE thoughts")
        connection.execute("DROP TABLE places")
        connection.execute("DROP TABLE intentions")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN started_by")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        connection.execute("INSERT INTO persons (person_id, created_ts) VALUES ('owner', 1.0)")
    connection.execute("PRAGMA user_version = 4")
    connection.close()
    for snapshot in backups.iterdir():
        snapshot.unlink()


def config_dir(path: Path, **files: str) -> Path:
    """Writes each of `files`, `local` and `jarvis`, as `<name>.yaml` under `path`."""
    path.mkdir()
    for name, text in files.items():
        (path / f"{name}.yaml").write_text(text)
    return path


def owner_name(path: Path) -> list[tuple]:
    connection = sqlite3.connect(path)
    rows = connection.execute("SELECT person_id, name FROM persons").fetchall()
    connection.close()
    return rows


async def open_with_config(path: Path, backups: Path, config: Path):
    database = Database()
    try:
        await database.open(path, backups, config)
    finally:
        await database.close()


async def test_a_version_4_owner_takes_the_name_of_the_old_owner_key(
    tmp_path: Path, version_2_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_4(version_2_database, path, backups)
    before = counts(path)
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Alex\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Alex")]
    assert counts(path) == before | {"thoughts": 0, "places": 0, "intentions": 0}
    assert user_version(path) == migrator.SCHEMA_VERSION
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v4-\d{8}T\d{6}Z\.db", snapshot.name)


def version_6(path: Path):
    """Builds a version-6 database: the current schema with the version-1 `turns` CHECKs."""
    connection = connect(path)
    connection.executescript(
        SCHEMA.replace("'barge_in','repair')", "'barge_in')").replace(
            "('clip_bank','none')", "('haiku_speculative','clip_bank','none')"
        )
    )
    with connection:
        drop_later_columns(connection)
        connection.execute("DROP TABLE places")
        connection.execute("DROP TABLE intentions")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        connection.execute("INSERT INTO conversations VALUES ('C-1', 1000.0, NULL, 1, NULL, NULL)")
        connection.execute(
            "INSERT INTO turns (turn_id, conversation_id, speaker, channel, t_start, t_end, text, "
            "bridge_source, created_ts) VALUES ('T-1', 'C-1', 'assistant', 'voice', 1000.0, "
            "1001.0, 'The paper is from 2021.', 'haiku_speculative', 1001.0)"
        )
        connection.execute(
            "INSERT INTO turns (turn_id, conversation_id, speaker, channel, t_start, t_end, text, "
            "created_ts) VALUES ('T-2', 'C-1', 'user', 'voice', 1002.0, 1003.0, "
            "'Hysteresis shows in the loop.', 1003.0)"
        )
        connection.execute(
            "INSERT INTO turns (turn_id, conversation_id, speaker, channel, t_start, t_end, text, "
            "created_ts) VALUES ('T-3', 'C-1', 'assistant', 'voice', 1004.0, 1005.0, "
            "'The loop is narrow.', 1005.0)"
        )
        connection.execute("INSERT INTO turn_fts (rowid, text) SELECT rowid, text FROM turns")
    connection.execute("PRAGMA user_version = 6")
    connection.close()


async def test_a_version_6_database_rebuilds_turns_with_repair_and_keeps_its_rows(
    tmp_path: Path,
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_6(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION
    connection = connect(path)
    rows = connection.execute(
        "SELECT turn_id, bridge_source, rowid FROM turns ORDER BY turn_id"
    ).fetchall()
    assert rows == [("T-1", "none", 1), ("T-2", None, 2), ("T-3", None, 3)]
    with connection:
        connection.execute(
            "INSERT INTO turns (turn_id, conversation_id, speaker, channel, t_start, t_end, text, "
            "end_of_turn_mode, created_ts) VALUES ('T-4', 'C-1', 'assistant', 'voice', 1006.0, "
            "1007.0, 'Actually, 2019.', 'repair', 1007.0)"
        )
    found = connection.execute(
        "SELECT t.turn_id FROM turn_fts JOIN turns t ON t.rowid = turn_fts.rowid "
        "WHERE turn_fts MATCH 'hysteresis'"
    ).fetchall()
    connection.close()
    assert found == [("T-2",)]
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v6-\d{8}T\d{6}Z\.db", snapshot.name)


def version_7(path: Path):
    """Builds a version-7 database: the current schema with the version-7 `worker_tasks`."""
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        drop_later_columns(connection)
        connection.execute("DROP TABLE intentions")
        connection.execute("DROP TABLE places")
        connection.execute("DROP TABLE worker_tasks")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
        connection.execute(
            "CREATE TABLE worker_tasks ("
            "task_id TEXT PRIMARY KEY, conversation_id TEXT, origin_turn_id TEXT, "
            "kind TEXT NOT NULL CHECK (kind IN ('answer','research')), question TEXT NOT NULL, "
            "effort TEXT NOT NULL CHECK (effort IN ('low','medium','high')), "
            "status TEXT NOT NULL CHECK (status IN "
            "('queued','running','done','failed','cancelled')), "
            "created_ts REAL NOT NULL, started_ts REAL, finished_ts REAL, "
            "speech TEXT, detail TEXT, sources TEXT NOT NULL DEFAULT '[]', cost_usd REAL, "
            "error TEXT, injected_ids TEXT NOT NULL DEFAULT '[]', gisted_ts REAL, "
            "started_by TEXT NOT NULL DEFAULT 'quick')"
        )
        connection.execute(
            "INSERT INTO worker_tasks (task_id, conversation_id, origin_turn_id, kind, question, "
            "effort, status, created_ts, started_ts, finished_ts, speech, detail, sources, "
            "cost_usd, error, injected_ids, gisted_ts, started_by) VALUES "
            "('K-1', 'C-1', NULL, 'research', 'Find the paper', 'low', 'done', 1000.0, "
            "1001.0, 1002.0, 'The paper is there.', NULL, '[]', 0.01, NULL, '[]', NULL, 'quick')"
        )
        connection.execute(
            "INSERT INTO worker_tasks (task_id, conversation_id, kind, question, effort, status, "
            "created_ts, started_by) VALUES "
            "('K-2', 'C-1', 'answer', 'Where is Berlin?', 'low', 'done', 1003.0, 'reflection')"
        )
    connection.execute("PRAGMA user_version = 7")
    connection.close()


async def test_a_version_7_database_migrates_to_16_with_every_task_kept(tmp_path: Path):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    version_7(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION
    connection = connect(path)
    rows = connection.execute(
        "SELECT rowid, task_id, kind, started_by, said, deliver, round, held, writes "
        "FROM worker_tasks ORDER BY task_id"
    ).fetchall()
    connection.close()
    assert [tuple(row) for row in rows] == [
        (1, "K-1", "research", "quick", "", "now", 1, 0, "[]"),
        (2, "K-2", "answer", "reflection", "", "now", 1, 0, "[]"),
    ]
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v7-\d{8}T\d{6}Z\.db", snapshot.name)
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


def version_8(path: Path):
    """Builds a version-8 database: the current schema with the version-8 `intentions`."""
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        drop_later_columns(connection)
        connection.execute("DROP TABLE briefings")
        connection.execute("DROP TABLE waiting_findings")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN model")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN worker_type")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN screen")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN owner_started")
        connection.execute("DROP TABLE intentions")
        connection.execute(migrator.INTENTIONS_TABLE_V8)
        connection.execute(migrator.INTENTIONS_INDEX_V8)
        connection.execute(
            "INSERT INTO intentions (intention_id, kind, text, trigger, due_ts, cue, status, "
            "created_ts, done_ts, turn_id) VALUES ('I-1', 'say', 'ask about the draft', "
            "'clock', 1100.0, NULL, 'open', 1000.0, NULL, NULL)"
        )
        connection.execute(
            "INSERT INTO intentions (intention_id, kind, text, trigger, due_ts, cue, status, "
            "created_ts, done_ts, turn_id) VALUES ('I-2', 'check', 'the grant comes up', "
            "'cue', NULL, 'the grant comes up', 'done', 1001.0, 1002.0, 'T-1')"
        )
    connection.execute("PRAGMA user_version = 8")
    connection.close()


async def test_a_version_8_database_migrates_to_9_with_every_intention_kept(tmp_path: Path):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    version_8(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION
    connection = connect(path)
    rows = connection.execute(
        "SELECT rowid, intention_id, kind, text, trigger, due_ts, cue, status, created_ts, "
        "done_ts, turn_id, task_id FROM intentions ORDER BY intention_id"
    ).fetchall()
    connection.close()
    assert [tuple(row) for row in rows] == [
        (
            1,
            "I-1",
            "say",
            "ask about the draft",
            "clock",
            1100.0,
            None,
            "open",
            1000.0,
            None,
            None,
            None,
        ),
        (
            2,
            "I-2",
            "check",
            "the grant comes up",
            "cue",
            None,
            "the grant comes up",
            "done",
            1001.0,
            1002.0,
            "T-1",
            None,
        ),
    ]
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v8-\d{8}T\d{6}Z\.db", snapshot.name)
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


def version_10(path: Path):
    """Builds a version-10 database: the current schema with the version-10 `intentions`."""
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        drop_later_columns(connection)
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN worker_type")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN screen")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN owner_started")
        connection.execute("DROP TABLE intentions")
        connection.execute(migrator.INTENTIONS_V9.replace("intentions_v9", "intentions"))
        connection.execute(migrator.INTENTIONS_INDEX_V8)
        connection.execute(
            "INSERT INTO intentions (intention_id, kind, text, trigger, due_ts, cue, status, "
            "created_ts, done_ts, turn_id, task_id) VALUES ('I-1', 'night', "
            "'is the lease fair?', 'night', NULL, NULL, 'open', 1000.0, NULL, NULL, NULL)"
        )
    connection.execute("PRAGMA user_version = 10")
    connection.close()


async def test_a_version_10_database_gains_the_curiosity_kind_with_every_intention_kept(
    tmp_path: Path,
):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    version_10(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION
    connection = connect(path)
    rows = connection.execute(
        "SELECT rowid, intention_id, kind, trigger FROM intentions ORDER BY intention_id"
    ).fetchall()
    assert [tuple(row) for row in rows] == [(1, "I-1", "night", "night")]
    with connection:
        connection.execute(
            "INSERT INTO intentions (intention_id, kind, text, trigger, status, created_ts) "
            "VALUES ('I-2', 'curiosity', 'urns', 'curiosity', 'open', 1001.0)"
        )
    found = connection.execute(
        "SELECT kind, trigger FROM intentions WHERE intention_id = 'I-2'"
    ).fetchone()
    connection.close()
    assert tuple(found) == ("curiosity", "curiosity")
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v10-\d{8}T\d{6}Z\.db", snapshot.name)
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


WORKER_TASKS_V14 = """CREATE TABLE worker_tasks (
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
  held INTEGER NOT NULL DEFAULT 0, model TEXT,
  owner_started INTEGER NOT NULL DEFAULT 0,
  screen INTEGER NOT NULL DEFAULT 0,
  worker_type TEXT
)"""


def version_14(path: Path):
    """Builds a version-14 database: the version-14 `worker_tasks` with two rows."""
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        drop_later_columns(connection)
        connection.execute("DROP TABLE worker_tasks")
        connection.execute(WORKER_TASKS_V14)
        connection.execute(
            "INSERT INTO worker_tasks (rowid, task_id, conversation_id, kind, question, effort, "
            "status, created_ts) VALUES (3, 'K-1', 'C-1', 'answer', 'Where is Berlin?', 'low', "
            "'done', 1000.0)"
        )
        connection.execute(
            "INSERT INTO worker_tasks (rowid, task_id, conversation_id, kind, question, effort, "
            "status, created_ts) VALUES (7, 'K-2', 'C-1', 'research', 'Find the paper', 'medium', "
            "'failed', 1001.0)"
        )
    connection.execute("PRAGMA user_version = 14")
    connection.close()


async def test_a_version_14_database_migrates_to_15_with_every_task_kept(tmp_path: Path):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    version_14(path)
    before = counts(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION
    after = counts(path)
    assert {table: after[table] for table in before} == before
    connection = connect(path)
    rows = connection.execute(
        "SELECT rowid, task_id, status, persistent FROM worker_tasks ORDER BY task_id"
    ).fetchall()
    with connection:
        connection.execute(
            "INSERT INTO worker_tasks (task_id, kind, question, effort, status, created_ts, "
            "persistent) VALUES ('K-3', 'answer', 'Plan the garden.', 'medium', 'waiting', "
            "1002.0, 1)"
        )
    waiting = connection.execute(
        "SELECT status, persistent FROM worker_tasks WHERE task_id = 'K-3'"
    ).fetchone()
    connection.close()
    assert [tuple(row) for row in rows] == [
        (3, "K-1", "done", 0),
        (7, "K-2", "failed", 0),
    ]
    assert tuple(waiting) == ("waiting", 1)
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v14-\d{8}T\d{6}Z\.db", snapshot.name)
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


async def test_a_version_15_database_gains_the_retry_columns_with_every_conversation_kept(
    tmp_path: Path,
):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        drop_later_columns(connection)
        connection.execute(
            "INSERT INTO conversations (conversation_id, started_ts, ended_ts, n_turns) "
            "VALUES ('C-1', 1000.0, 1100.0, 4)"
        )
    connection.execute("PRAGMA user_version = 15")
    connection.close()
    before = counts(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION
    after = counts(path)
    assert {table: after[table] for table in before} == before
    connection = connect(path)
    row = connection.execute(
        "SELECT conversation_id, ingest_attempts, ingest_parked_ts, capture_attempts, "
        "capture_retry_ts FROM conversations"
    ).fetchone()
    connection.close()
    assert tuple(row) == ("C-1", 0, None, 0, None)
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v15-\d{8}T\d{6}Z\.db", snapshot.name)
    assert user_version(snapshot) == 15
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


async def test_a_version_16_database_gains_the_skills_column_with_every_task_kept(
    tmp_path: Path,
):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN skills")
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        connection.execute(
            "INSERT INTO worker_tasks (task_id, kind, question, effort, status, created_ts) "
            "VALUES ('K-1', 'answer', 'Where is Berlin?', 'low', 'done', 1000.0)"
        )
    connection.execute("PRAGMA user_version = 16")
    connection.close()
    before = counts(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION == 19
    assert {table: counts(path)[table] for table in before} == before
    connection = connect(path)
    row = connection.execute("SELECT task_id, skills FROM worker_tasks").fetchone()
    connection.close()
    assert tuple(row) == ("K-1", "[]")
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v16-\d{8}T\d{6}Z\.db", snapshot.name)
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


async def test_a_version_17_database_gains_the_exchange_summaries_table_with_every_row_kept(
    tmp_path: Path,
):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("DROP TABLE exchange_summaries")
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        connection.execute(
            "INSERT INTO worker_tasks (task_id, kind, question, effort, status, created_ts) "
            "VALUES ('K-1', 'answer', 'Where is Berlin?', 'low', 'done', 1000.0)"
        )
    connection.execute("PRAGMA user_version = 17")
    connection.close()
    before = counts(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION == 19
    assert {table: counts(path)[table] for table in before} == before
    assert counts(path)["exchange_summaries"] == 0
    connection = connect(path)
    with connection:
        connection.execute(
            "INSERT INTO exchange_summaries (ref, conversation_id, ts, summary) VALUES "
            "('T-1', 'C-1', 1.0, 'first'), ('T-1', 'C-1', 2.0, 'second')"
        )
    connection.close()
    assert counts(path)["exchange_summaries"] == 2
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v17-\d{8}T\d{6}Z\.db", snapshot.name)
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


async def test_a_version_18_database_gains_the_source_and_opener_columns_with_every_row_kept(
    tmp_path: Path,
):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("ALTER TABLE turns DROP COLUMN source")
        connection.execute("ALTER TABLE turns DROP COLUMN opener_text")
        connection.execute(
            "INSERT INTO conversations (conversation_id, started_ts) VALUES ('C-1', 1.0)"
        )
        connection.execute(
            "INSERT INTO turns (turn_id, conversation_id, speaker, channel, t_start, t_end, text, "
            "created_ts) VALUES ('T-1', 'C-1', 'user', 'voice', 1.0, 2.0, 'hello', 2.0), "
            "('T-2', 'C-1', 'assistant', 'voice', 3.0, 4.0, 'Right, hello', 4.0)"
        )
        connection.execute("INSERT INTO turn_fts (rowid, text) SELECT rowid, text FROM turns")
    connection.execute("PRAGMA user_version = 18")
    connection.close()
    before = counts(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION == 19
    assert {table: counts(path)[table] for table in before} == before
    connection = connect(path)
    rows = connection.execute("SELECT turn_id, source, opener_text FROM turns ORDER BY t_start")
    assert [tuple(row) for row in rows] == [("T-1", "owner", None), ("T-2", "system1", None)]
    connection.close()
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v18-\d{8}T\d{6}Z\.db", snapshot.name)
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


async def test_a_snapshot_and_its_directory_are_private(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_7(path)
    await open_and_close(path, backups)
    [snapshot] = backups.iterdir()
    assert stat.S_IMODE(snapshot.stat().st_mode) == 0o600
    assert stat.S_IMODE(backups.stat().st_mode) == 0o700


async def test_a_database_at_a_newer_version_raises_and_keeps_its_version(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await open_and_close(path, backups)
    connection = connect(path)
    newer = migrator.SCHEMA_VERSION + 1
    with connection:
        connection.execute(f"PRAGMA user_version = {newer}")
    connection.close()
    with pytest.raises(RuntimeError, match=f"above {migrator.SCHEMA_VERSION}"):
        await open_and_close(path, backups)
    assert user_version(path) == newer
    assert not backups.exists()
