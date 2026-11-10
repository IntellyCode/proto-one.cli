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
from tests.memory.samples import version_1, version_2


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
        5,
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
    migrator.Migrator(connection, path, tmp_path / "backups", None).run()
    connection.close()
    assert user_version(path) == 5
    assert "links" not in schema(path)


def test_the_migration_commits_version_5_with_its_schema_changes(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    version_1(path)
    connection = connect(path)
    migrator.Migrator(connection, path, tmp_path / "backups", None).run()
    connection.close()
    assert user_version(path) == 5
    assert "'gist','note'" in schema(path)["memories"]
    assert "visibility" in schema(path)["memories"]
    tables = {"persons", "person_names", "voice_profiles", "speaker_corrections"}
    assert tables <= schema(path).keys()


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


async def test_a_fresh_database_opens_at_version_5_without_a_snapshot(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await open_and_close(path, backups)
    assert user_version(path) == 5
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


async def test_a_version_2_database_migrates_to_version_5_as_the_owners_rows(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_2(path)
    before = counts(path)
    await open_and_close(path, backups)
    after = counts(path)
    assert {table: after[table] for table in before} == before
    assert user_version(path) == 5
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


async def test_a_migrated_version_2_schema_equals_a_fresh_version_5_schema(tmp_path: Path):
    migrated, fresh = tmp_path / "migrated.db", tmp_path / "fresh.db"
    version_2(migrated)
    await open_and_close(migrated, tmp_path / "backups")
    await open_and_close(fresh, tmp_path / "backups")
    assert schema(migrated) == schema(fresh)


async def version_3(path: Path, backups: Path):
    """Builds a version-3 database: the current schema without `speaker_corrections`."""
    version_2(path)
    await open_and_close(path, backups)
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("DROP TABLE speaker_corrections")
    connection.execute("PRAGMA user_version = 3")
    connection.close()
    for snapshot in backups.iterdir():
        snapshot.unlink()


async def test_a_version_3_database_gains_the_corrections_table_after_a_snapshot(
    tmp_path: Path,
):
    path, backups, fresh = tmp_path / "jarvis.db", tmp_path / "backups", tmp_path / "fresh.db"
    await version_3(path, backups)
    before = counts(path)
    await open_and_close(path, backups)
    after = counts(path)
    assert after == before | {"speaker_corrections": 0}
    assert user_version(path) == 5
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v3-\d{8}T\d{6}Z\.db", snapshot.name)
    assert counts(snapshot) == before
    assert user_version(snapshot) == 3
    await open_and_close(fresh, tmp_path / "fresh-backups")
    assert schema(path) == schema(fresh)


async def test_a_version_3_raise_before_commit_keeps_version_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_3(path, backups)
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


async def version_4(path: Path, backups: Path):
    """Builds a version-4 database whose owner is stored without a name."""
    version_2(path)
    await open_and_close(path, backups)
    connection = sqlite3.connect(path)
    with connection:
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


async def test_a_version_4_owner_takes_the_name_of_the_old_owner_key(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_4(path, backups)
    before = counts(path)
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Denis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Denis")]
    assert counts(path) == before
    assert user_version(path) == 5
    [snapshot] = backups.iterdir()
    assert re.fullmatch(r"jarvis-v4-\d{8}T\d{6}Z\.db", snapshot.name)


async def test_the_local_owner_key_comes_before_the_default_one(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_4(path, backups)
    config = config_dir(
        tmp_path / "config", local="owner:\n  name: Max\n", jarvis="owner:\n  name: Denis\n"
    )
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Max")]


async def test_without_the_old_key_the_owner_stays_unnamed(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_4(path, backups)
    config = config_dir(tmp_path / "config", jarvis="listen:\n  name: Jarvis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", None)]
    assert user_version(path) == 5


async def test_a_named_owner_keeps_its_name(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    await version_4(path, backups)
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("UPDATE persons SET name = 'Denis Zenios'")
    connection.close()
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Denis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Denis Zenios")]


async def test_a_version_2_owner_takes_the_old_name_with_its_new_row(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_2(path)
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Denis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == [("owner", "Denis")]


async def test_a_fresh_database_leaves_the_owner_to_be_learned(tmp_path: Path):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    config = config_dir(tmp_path / "config", jarvis="owner:\n  name: Denis\n")
    await open_with_config(path, backups, config)
    assert owner_name(path) == []
    assert user_version(path) == 5


async def test_a_version_2_count_mismatch_rolls_back_and_keeps_version_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path, backups = tmp_path / "jarvis.db", tmp_path / "backups"
    version_2(path)
    before, tables = counts(path), schema(path)
    dropped = "DELETE FROM turns WHERE turn_id = 'T-2'"
    monkeypatch.setattr(migrator, "OWNED_ROWS_V3", [*migrator.OWNED_ROWS_V3, dropped])
    with pytest.raises(MigrationError, match="turns") as error:
        await open_and_close(path, backups)
    assert (error.value.table, error.value.expected, error.value.found) == ("turns", 2, 1)
    assert user_version(path) == 2
    assert counts(path) == before
    assert schema(path) == tables
    assert len(list(backups.iterdir())) == 1
