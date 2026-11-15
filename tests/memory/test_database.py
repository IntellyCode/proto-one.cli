import asyncio
import sqlite3
import stat
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from jarvis.memory.database import Database


async def test_open_sets_wal_foreign_keys_and_sqlite_vec(tmp_path: Path):
    def pragmas(connection: sqlite3.Connection):
        return (
            connection.execute("PRAGMA journal_mode").fetchone()[0],
            connection.execute("PRAGMA foreign_keys").fetchone()[0],
            connection.execute("SELECT vec_version()").fetchone()[0],
        )

    database = Database()
    try:
        await database.open(tmp_path / "jarvis.db")
        assert await database.run(pragmas) == ("wal", 1, "v0.1.9")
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


class GatedExecutor:
    """Wraps the db executor and holds every BEGIN on the db thread until `release` is set."""

    def __init__(self, executor: ThreadPoolExecutor):
        self._executor = executor
        self.begun = threading.Event()
        self.release = threading.Event()

    def submit(self, fn, *args):
        """Submits `fn(*args)`, gated when it is a BEGIN."""
        if args != ("BEGIN",):
            return self._executor.submit(fn, *args)

        def gated():
            self.begun.set()
            self.release.wait(5.0)
            return fn(*args)

        return self._executor.submit(gated)

    def shutdown(self):
        """Shuts the wrapped executor down."""
        self._executor.shutdown()


async def test_a_cancellation_at_begin_leaves_no_open_transaction(database: Database):
    gate = GatedExecutor(database._executor)
    database._executor = gate

    async def block():
        async with database.transaction():
            await database.run(insert("a"))

    task = asyncio.create_task(block())
    await asyncio.to_thread(gate.begun.wait, 5.0)
    task.cancel()
    gate.release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not await database.run(lambda connection: connection.in_transaction)
    assert database._owner_task is None
    async with database.transaction():
        await database.run(insert("b"))
    keys = await database.run(
        lambda connection: [row[0] for row in connection.execute("SELECT key FROM kv")]
    )
    assert keys == ["b"]


def insert(key: str):
    return lambda connection: connection.execute(
        "INSERT INTO kv (key, value, updated_ts) VALUES (?, 'v', 0)", (key,)
    )


async def test_a_task_created_inside_a_transaction_waits_for_the_block(database: Database):
    with pytest.raises(RuntimeError):
        async with database.transaction():
            child = asyncio.create_task(database.run(insert("child")))
            await asyncio.sleep(0)
            await database.run(insert("parent"))
            raise RuntimeError("roll back")
    await child
    keys = await database.run(
        lambda connection: [row[0] for row in connection.execute("SELECT key FROM kv")]
    )
    assert keys == ["child"]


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

