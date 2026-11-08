import hashlib
import re
import sqlite3
from pathlib import Path

import pytest
import sqlite_vec

from jarvis.memory import database as database_module
from jarvis.memory import migrator
from jarvis.memory.database import Database
from jarvis.memory.migration_error import MigrationError
from tests.memory.samples import version_1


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


async def test_migration_keeps_every_row_and_rowid(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_1(path)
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
        2,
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


async def test_migrated_schema_equals_a_fresh_version_2_schema(tmp_path: Path):
    migrated, fresh = tmp_path / "migrated.db", tmp_path / "fresh.db"
    version_1(migrated)
    await open_and_close(migrated, tmp_path / "backups")
    await open_and_close(fresh, tmp_path / "backups")
    assert schema(migrated) == schema(fresh)


async def test_migrated_memories_accept_the_version_2_kinds(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_1(path)
    await open_and_close(path, tmp_path / "backups")
    connection = connect(path)
    with connection:
        connection.execute(
            "INSERT INTO memories (id, kind, text, importance, last_accessed_ts, created_ts, "
            "author) VALUES ('M-4', 'gist', 'Knight on uncertainty', 0.5, 0, 0, 'sleep_agent')"
        )
    connection.close()


async def test_a_second_open_leaves_the_file_and_the_backups_unchanged(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_1(path)
    await open_and_close(path, backups)
    file, snapshots = digest(path), {entry.name: digest(entry) for entry in backups.iterdir()}
    await open_and_close(path, backups)
    assert digest(path) == file
    assert {entry.name: digest(entry) for entry in backups.iterdir()} == snapshots


async def test_a_count_mismatch_raises_and_leaves_the_database_at_version_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_1(path)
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


def version_1_with_links(path: Path):
    """Builds a round-1 database carrying the retired `links` table."""
    version_1(path)
    connection = connect(path)
    with connection:
        connection.execute("CREATE TABLE links (source_id TEXT, target_id TEXT, weight REAL)")
        connection.execute("INSERT INTO links VALUES ('M-1', 'M-2', 1.0)")
    connection.close()


def test_the_migration_drops_the_retired_links_table(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_1_with_links(path)
    connection = connect(path)
    migrator.Migrator(connection, path, tmp_path / "backups").run()
    connection.close()
    assert user_version(path) == 2
    assert "links" not in schema(path)


def test_the_migration_commits_version_2_with_its_schema_changes(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_1(path)
    connection = connect(path)
    migrator.Migrator(connection, path, tmp_path / "backups").run()
    connection.close()
    assert user_version(path) == 2
    assert "'gist','note'" in schema(path)["memories"]


class CrashingCommit(sqlite3.Connection):
    """A connection whose `commit` raises before anything commits."""

    def commit(self):
        """Raises as a crash right before the commit would."""
        raise RuntimeError("crash before commit")


async def test_a_raise_before_commit_leaves_version_1_and_the_original_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_1(path)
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


async def test_an_fts_integrity_failure_raises_a_migration_error_with_its_cause(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_1(path)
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


async def test_a_fresh_database_opens_at_version_2_without_a_snapshot(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await open_and_close(path, backups)
    assert user_version(path) == 2
    assert not backups.exists()
