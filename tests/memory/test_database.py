import asyncio
import sqlite3
import stat
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from jarvis.memory import database as database_module
from jarvis.memory import migrator
from jarvis.memory.database import SCHEMA, Database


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


async def tables(database: Database) -> list[str]:
    """Returns the names of every table, in name order."""
    return await database.run(
        lambda connection: [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
    )


async def version(database: Database) -> int:
    """Returns the database's `user_version`."""
    return await database.run(
        lambda connection: connection.execute("PRAGMA user_version").fetchone()[0]
    )


async def test_schema_applies_twice(tmp_path: Path):
    """Applying the schema on every open leaves the same tables at the current version."""
    path = tmp_path / "jarvis.db"
    first: list[str] = []
    for _ in range(2):
        database = Database()
        await database.open(path)
        await database.run(lambda connection: connection.executescript(SCHEMA))
        if not first:
            first = await tables(database)
        await database.close()
    database = Database()
    await database.open(path)
    assert await tables(database) == first
    assert await version(database) == migrator.SCHEMA_VERSION
    await database.close()


async def test_a_new_database_file_is_private(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    database = Database()
    await database.open(path)
    await database.run(insert("a"))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.with_name("jarvis.db-wal").stat().st_mode) == 0o600
    await database.close()


async def test_an_existing_database_keeps_its_mode(tmp_path: Path):
    path = tmp_path / "jarvis.db"
    path.touch(mode=0o644)
    database = Database()
    await database.open(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    await database.close()


async def test_run_executes_on_the_db_thread(database: Database):
    name = await database.run(lambda connection: threading.current_thread().name)
    assert name.startswith("db")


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


def db_threads(database: Database) -> list[str]:
    return [thread.name for thread in database._executor._threads if thread.is_alive()]


async def test_close_after_a_failed_open_stops_the_db_thread(tmp_path: Path, monkeypatch):
    connections: list[sqlite3.Connection] = []
    connect = sqlite3.connect

    def failing_load(connection: sqlite3.Connection):
        connections.append(connection)
        raise sqlite3.OperationalError("sqlite-vec failed to load")

    monkeypatch.setattr(
        database_module.sqlite3, "connect", lambda path: connect(path, check_same_thread=False)
    )
    monkeypatch.setattr(database_module.sqlite_vec, "load", failing_load)
    database = Database()
    with pytest.raises(sqlite3.OperationalError, match="sqlite-vec"):
        await database.open(tmp_path / "jarvis.db")
    await database.close()
    await database.close()
    assert db_threads(database) == []
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connections[0].execute("SELECT 1")


async def test_close_twice_stops_the_db_thread(tmp_path: Path):
    database = Database()
    await database.open(tmp_path / "jarvis.db")
    await database.close()
    await database.close()
    assert db_threads(database) == []


async def test_in_transaction_holds_while_a_transaction_block_is_open(database: Database):
    assert database.in_transaction is False
    async with database.transaction():
        assert database.in_transaction is True
    assert database.in_transaction is False
    with pytest.raises(RuntimeError):
        async with database.transaction():
            raise RuntimeError("roll back")
    assert database.in_transaction is False
