import sqlite3
import stat
from pathlib import Path

import pytest

from jarvis.memory.database import Database


async def test_open_sets_wal_and_foreign_keys(tmp_path: Path):
    def pragmas(connection: sqlite3.Connection):
        return (
            connection.execute("PRAGMA journal_mode").fetchone()[0],
            connection.execute("PRAGMA foreign_keys").fetchone()[0],
        )

    database = Database()
    try:
        await database.open(tmp_path / "jarvis.db")
        assert await database.run(pragmas) == ("wal", 1)
    finally:
        await database.close()


async def test_a_new_database_file_is_private(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    database = Database()
    await database.open(path)
    await database.run(insert("a"))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.with_name("jarvis.db-wal").stat().st_mode) == 0o600
    await database.close()


def insert(key: str):
    return lambda connection: connection.execute(
        "INSERT INTO kv (key, value, updated_ts) VALUES (?, 'v', 0)", (key,)
    )


async def test_run_rolls_back_when_fn_raises(database: Database):
    def failing(connection: sqlite3.Connection):
        connection.execute("INSERT INTO kv (key, value, updated_ts) VALUES ('a', 'b', 0)")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await database.run(failing)
    count = await database.run(
        lambda connection: connection.execute("SELECT COUNT(*) FROM kv").fetchone()[0]
    )
    assert count == 0
