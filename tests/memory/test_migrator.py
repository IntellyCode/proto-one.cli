import hashlib
import re
import shutil
import sqlite3
import stat
from pathlib import Path

import pytest
import sqlite_vec

from jarvis.memory import database as database_module
from jarvis.memory import migrator
from jarvis.memory.database import SCHEMA, Database
from jarvis.memory.migration_error import MigrationError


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
    """Returns each schema object's SQL at `path`, in one canonical spelling."""
    connection = sqlite3.connect(path)
    rows = connection.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")
    result = {
        name: re.sub(r"\s*([(),])\s*", r"\1", re.sub(r"\s+", " ", sql.replace('"', "")))
        for name, sql in rows
    }
    connection.close()
    return result


def user_version(path: Path) -> int:
    connection = sqlite3.connect(path)
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    connection.close()
    return version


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


async def test_migrated_memories_accept_the_version_2_kinds(
    tmp_path: Path, version_1_database: Path
):
    path = tmp_path / "jarvis.db"
    shutil.copy(version_1_database, path)
    await open_and_close(path, tmp_path / "backups")
    connection = connect(path)
    with connection:
        connection.execute(
            "INSERT INTO memories (id, kind, text, importance, last_accessed_ts, created_ts, "
            "author) VALUES ('M-4', 'gist', 'Knight on uncertainty', 0.5, 0, 0, 'sleep_agent')"
        )
    assert connection.execute("SELECT kind FROM memories WHERE id = 'M-4'").fetchone()[0] == "gist"
    connection.close()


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


def version_1_with_links(template: Path, path: Path):
    """Builds a version-1 database carrying the retired `links` table."""
    shutil.copy(template, path)
    connection = connect(path)
    with connection:
        connection.execute("CREATE TABLE links (source_id TEXT, target_id TEXT, weight REAL)")
        connection.execute("INSERT INTO links VALUES ('M-1', 'M-2', 1.0)")
    connection.close()


def test_the_migration_drops_the_retired_links_table(tmp_path: Path, version_1_database: Path):
    path = tmp_path / "jarvis.db"
    version_1_with_links(version_1_database, path)
    connection = connect(path)
    migrator.Migrator(connection, path, tmp_path / "backups", None).run()
    connection.close()
    assert user_version(path) == migrator.SCHEMA_VERSION
    assert "links" not in schema(path)


def test_the_migration_commits_version_10_with_its_schema_changes(
    tmp_path: Path, version_1_database: Path
):
    path = tmp_path / "jarvis.db"
    shutil.copy(version_1_database, path)
    connection = connect(path)
    migrator.Migrator(connection, path, tmp_path / "backups", None).run()
    connection.close()
    assert user_version(path) == migrator.SCHEMA_VERSION
    assert "'gist','note'" in schema(path)["memories"]
    assert "visibility" in schema(path)["memories"]
    tables = {"persons", "person_names", "voice_profiles", "speaker_corrections", "thoughts"}
    assert tables <= schema(path).keys()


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


async def test_an_fts_integrity_failure_raises_a_migration_error_with_its_cause(
    tmp_path: Path, version_1_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    shutil.copy(version_1_database, path)
    corrupt = connect(path)
    with corrupt:
        corrupt.execute("INSERT INTO memory_fts (rowid, text) VALUES (9, 'unrelated words')")
    corrupt.close()
    tables = schema(path)
    with pytest.raises(MigrationError, match="memory_fts") as error:
        await open_and_close(path, backups)
    assert isinstance(error.value.__cause__, sqlite3.DatabaseError)
    assert user_version(path) == 0
    assert schema(path) == tables
    assert len(list(backups.iterdir())) == 1


async def test_a_fresh_database_opens_at_version_10_without_a_snapshot(tmp_path: Path):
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


async def test_a_version_2_database_migrates_to_version_10_as_the_owners_rows(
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


async def test_a_migrated_version_2_schema_equals_a_fresh_version_10_schema(
    tmp_path: Path, version_2_database: Path
):
    migrated, fresh = tmp_path / "migrated.db", tmp_path / "fresh.db"
    shutil.copy(version_2_database, migrated)
    await open_and_close(migrated, tmp_path / "backups")
    await open_and_close(fresh, tmp_path / "backups")
    assert schema(migrated) == schema(fresh)


async def version_3(template: Path, path: Path, backups: Path):
    """Builds a version-3 database: the current schema without `speaker_corrections`."""
    shutil.copy(template, path)
    await open_and_close(path, backups)
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("DROP TABLE speaker_corrections")
        connection.execute("DROP TABLE thoughts")
        connection.execute("DROP TABLE places")
        connection.execute("DROP TABLE intentions")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN started_by")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
    connection.execute("PRAGMA user_version = 3")
    connection.close()
    for snapshot in backups.iterdir():
        snapshot.unlink()


async def test_a_version_3_database_gains_the_corrections_table_after_a_snapshot(
    tmp_path: Path, version_2_database: Path
):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    await version_3(version_2_database, path, backups)
    before = counts(path)
    await open_and_close(path, backups)
    after = counts(path)
    assert after == before | {
        "speaker_corrections": 0,
        "thoughts": 0,
        "places": 0,
        "intentions": 0,
    }
    assert user_version(path) == migrator.SCHEMA_VERSION
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v3-\d{8}T\d{6}Z\.db", snapshot.name)
    assert counts(snapshot) == before
    assert user_version(snapshot) == 3
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


async def test_a_version_3_raise_before_commit_keeps_version_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version_2_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_3(version_2_database, path, backups)
    before, tables = counts(path), schema(path)
    connect = sqlite3.connect
    monkeypatch.setattr(
        database_module.sqlite3, "connect", lambda path: connect(path, factory=CrashingCommit)
    )
    with pytest.raises(RuntimeError, match="crash before commit"):
        await open_and_close(path, backups)
    monkeypatch.undo()
    assert user_version(path) == 3
    assert schema(path) == tables
    assert counts(path) == before


async def version_4(template: Path, path: Path, backups: Path):
    """Builds a version-4 database whose owner is stored without a name."""
    shutil.copy(template, path)
    await open_and_close(path, backups)
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("DROP TABLE thoughts")
        connection.execute("DROP TABLE places")
        connection.execute("DROP TABLE intentions")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN started_by")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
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
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Denis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Denis")]
    assert counts(path) == before | {"thoughts": 0, "places": 0, "intentions": 0}
    assert user_version(path) == migrator.SCHEMA_VERSION
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v4-\d{8}T\d{6}Z\.db", snapshot.name)


async def test_the_local_owner_key_comes_before_the_default_one(
    tmp_path: Path, version_2_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_4(version_2_database, path, backups)
    config = config_dir(
        tmp_path / "config", local="owner:\n  name: Max\n", jarvis="owner:\n  name: Denis\n"
    )
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Max")]


async def test_without_the_old_key_the_owner_stays_unnamed(
    tmp_path: Path, version_2_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_4(version_2_database, path, backups)
    config = config_dir(tmp_path / "config", jarvis="listen:\n  name: Jarvis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", None)]
    assert user_version(path) == migrator.SCHEMA_VERSION


async def test_a_named_owner_keeps_its_name(tmp_path: Path, version_2_database: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_4(version_2_database, path, backups)
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("UPDATE persons SET name = 'Denis Zenios'")
    connection.close()
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Denis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Denis Zenios")]


async def test_a_version_2_owner_takes_the_old_name_with_its_new_row(
    tmp_path: Path, version_2_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    shutil.copy(version_2_database, path)
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Denis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Denis")]


async def test_a_fresh_database_leaves_the_owner_to_be_learned(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Denis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == []
    assert user_version(path) == migrator.SCHEMA_VERSION


async def test_a_version_2_count_mismatch_rolls_back_and_keeps_version_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version_2_database: Path
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    shutil.copy(version_2_database, path)
    before, tables = counts(path), schema(path)
    dropped = "DELETE FROM pauses WHERE pause_id = 'P-1'"
    monkeypatch.setattr(migrator, "OWNED_ROWS_V3", [*migrator.OWNED_ROWS_V3, dropped])
    with pytest.raises(MigrationError, match="pauses") as error:
        await open_and_close(path, backups)
    assert (error.value.table, error.value.expected, error.value.found) == ("pauses", 1, 0)
    assert user_version(path) == 2
    assert counts(path) == before
    assert schema(path) == tables
    assert len(list(backups.iterdir())) == 1


async def version_5(template: Path, path: Path, backups: Path):
    """Builds a version-5 database: the current schema without `thoughts`, holding a person."""
    shutil.copy(template, path)
    await open_and_close(path, backups)
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("DROP TABLE thoughts")
        connection.execute("DROP TABLE places")
        connection.execute("DROP TABLE intentions")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN started_by")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
        connection.execute(
            "INSERT INTO persons (person_id, name, created_ts) VALUES ('owner', 'D', 1)"
        )
    connection.execute("PRAGMA user_version = 5")
    connection.close()
    for snapshot in backups.iterdir():
        snapshot.unlink()


async def test_a_version_5_database_gains_the_thoughts_table_and_keeps_its_rows(
    tmp_path: Path, version_2_database: Path
):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    await version_5(version_2_database, path, backups)
    before = counts(path)
    await open_and_close(path, backups)
    assert counts(path) == before | {"thoughts": 0, "places": 0, "intentions": 0}
    assert owner_name(path) == [("owner", "D")]
    assert user_version(path) == migrator.SCHEMA_VERSION
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v5-\d{8}T\d{6}Z\.db", snapshot.name)
    assert counts(snapshot) == before
    assert user_version(snapshot) == 5
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


def version_6(path: Path):
    """Builds a version-6 database: the current schema with the version-1 `turns` CHECKs."""
    connection = connect(path)
    connection.executescript(
        SCHEMA.replace("'barge_in','repair')", "'barge_in')").replace(
            "('clip_bank','none')", "('haiku_speculative','clip_bank','none')"
        )
    )
    with connection:
        connection.execute("DROP TABLE places")
        connection.execute("DROP TABLE intentions")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
        connection.execute(
            "INSERT INTO conversations VALUES ('C-1', 1000.0, NULL, 1, NULL, NULL)"
        )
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


async def test_a_version_7_database_migrates_to_9_with_every_task_kept(tmp_path: Path):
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


async def test_migrated_tasks_accept_the_code_and_write_kinds(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_7(path)
    await open_and_close(path, tmp_path / "backups")
    connection = connect(path)
    with connection:
        connection.execute(
            "INSERT INTO worker_tasks (task_id, kind, question, effort, status, created_ts) "
            "VALUES ('K-3', 'code', 'Write the fix', 'low', 'queued', 1004.0)"
        )
        connection.execute(
            "INSERT INTO worker_tasks (task_id, kind, question, effort, status, created_ts) "
            "VALUES ('K-4', 'write', 'Draft the letter', 'medium', 'queued', 1005.0)"
        )
    kinds = connection.execute(
        "SELECT task_id, kind FROM worker_tasks WHERE task_id IN ('K-3', 'K-4') ORDER BY task_id"
    ).fetchall()
    connection.close()
    assert [tuple(row) for row in kinds] == [("K-3", "code"), ("K-4", "write")]


def version_8(path: Path):
    """Builds a version-8 database: the current schema with the version-8 `intentions`."""
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("DROP TABLE briefings")
        connection.execute("DROP TABLE waiting_findings")
        connection.execute("ALTER TABLE turns DROP COLUMN off_record")
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN model")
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


def version_9(path: Path):
    """Builds a version-9 database: the current schema without the version-10 `model` column."""
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
        connection.execute("ALTER TABLE worker_tasks DROP COLUMN model")
        connection.execute(
            "INSERT INTO worker_tasks (task_id, conversation_id, kind, question, effort, status, "
            "created_ts, round, held) VALUES ('K-1', 'C-1', 'research', 'Find the paper', 'low', "
            "'done', 1000.0, 2, 1)"
        )
    connection.execute("PRAGMA user_version = 9")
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


async def test_migrated_intentions_accept_the_night_kind(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_8(path)
    await open_and_close(path, tmp_path / "backups")
    connection = connect(path)
    with connection:
        connection.execute(
            "INSERT INTO intentions (intention_id, kind, text, trigger, status, created_ts) "
            "VALUES ('I-3', 'night', 'what came of the letter?', 'night', 'open', 1003.0)"
        )
    row = connection.execute(
        "SELECT kind, trigger, task_id FROM intentions WHERE intention_id = 'I-3'"
    ).fetchone()
    connection.close()
    assert tuple(row) == ("night", "night", None)


async def test_a_version_9_database_gains_the_task_model(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_9(path)
    await open_and_close(path, backups)
    assert user_version(path) == migrator.SCHEMA_VERSION
    connection = connect(path)
    rows = connection.execute(
        "SELECT task_id, conversation_id, kind, question, status, round, held, model "
        "FROM worker_tasks"
    ).fetchall()
    connection.close()
    assert [tuple(row) for row in rows] == [
        ("K-1", "C-1", "research", "Find the paper", "done", 2, 1, None)
    ]


def version_10(path: Path):
    """Builds a version-10 database: the current schema with the version-10 `intentions`."""
    connection = connect(path)
    connection.executescript(SCHEMA)
    with connection:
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


async def test_version_9_adds_off_record_with_default_zero(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_6(path)
    await open_and_close(path, tmp_path / "backups")
    connection = connect(path)
    rows = connection.execute("SELECT turn_id, off_record FROM turns ORDER BY turn_id").fetchall()
    connection.close()
    assert [tuple(row) for row in rows] == [("T-1", 0), ("T-2", 0), ("T-3", 0)]


async def test_version_9_creates_briefings_and_waiting_findings(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_8(path)
    tables = {"briefings", "waiting_findings", "waiting_findings_open"}
    assert tables & schema(path).keys() == set()
    await open_and_close(path, tmp_path / "backups")
    assert tables <= schema(path).keys()


async def test_version_8_creates_places_and_intentions(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_7(path)
    assert {"places", "intentions", "intentions_open"} & schema(path).keys() == set()
    await open_and_close(path, tmp_path / "backups")
    tables = schema(path)
    assert {"places", "intentions", "intentions_open"} <= tables.keys()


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
