import asyncio
import os
import sqlite3
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import sqlite_vec
from loguru import logger

from jarvis.memory.migrator import SCHEMA_VERSION, Migrator

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()


class Database:
    """The SQLite connection and the single `db` thread that runs every statement on it.

    The connection loads sqlite-vec, runs in WAL mode with foreign keys on, and returns rows as
    `sqlite3.Row`.
    """

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="db")
        self._connection: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._owner_task: asyncio.Task[object] | None = None

    async def open(
        self, path: Path, backups_dir: Path | None = None, config_dir: Path | None = None
    ) -> None:
        """Opens the database file at `path` on the db thread at schema version `SCHEMA_VERSION`.

        The open runs `Migrator` on the connection, then applies `schema.sql` and sets
        `PRAGMA user_version` to `SCHEMA_VERSION` when it holds another value.

        Args:
            path: The database file.
            backups_dir: The directory of the pre-migration snapshot; the `backups` directory
                beside `path` when None.
            config_dir: The config directory whose YAML files name the owner of a migrated
                database, or None for a migration that leaves the owner's name as stored.
        """
        backups_dir = path.parent / "backups" if backups_dir is None else backups_dir
        loop = asyncio.get_running_loop()
        self._connection = await loop.run_in_executor(
            self._executor, _connect, path, backups_dir, config_dir
        )
        logger.info("Opened database {}", path)

    @property
    def in_transaction(self) -> bool:
        """Whether a `transaction()` block is open."""
        return self._owner_task is not None

    async def run[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Runs `fn` on the db thread inside one transaction and returns its result.

        The transaction commits when `fn` returns and rolls back when it raises. Inside a
        `transaction()` block, a call from the task that opened the block runs `fn` within that
        block's transaction, and calls from every other task wait for the block to end.
        """
        loop = asyncio.get_running_loop()
        if self._owner_task is not None and asyncio.current_task() is self._owner_task:
            return await loop.run_in_executor(self._executor, fn, self._connection)
        async with self._lock:
            return await loop.run_in_executor(self._executor, self._transaction, fn)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        """Runs every `run()` call of the current task inside the block as one transaction.

        The transaction commits when the block exits cleanly and rolls back when it raises or is
        cancelled. Other tasks' `run()` calls wait until the block ends. A raise or cancellation at
        any point, BEGIN and commit included, queues a shielded rollback on the db thread, which
        rolls back whatever transaction the connection holds when it runs.
        """
        loop = asyncio.get_running_loop()
        async with self._lock:
            self._owner_task = asyncio.current_task()
            try:
                await loop.run_in_executor(self._executor, self._connection.execute, "BEGIN")
                yield
                await loop.run_in_executor(self._executor, self._connection.commit)
            except BaseException:
                await asyncio.shield(loop.run_in_executor(self._executor, self._rollback))
                raise
            finally:
                self._owner_task = None

    async def close(self) -> None:
        """Closes the open connection and stops the db thread; a second call finds both closed."""
        connection, self._connection = self._connection, None
        try:
            if connection is not None:
                await asyncio.get_running_loop().run_in_executor(self._executor, connection.close)
        finally:
            self._executor.shutdown()

    def _transaction[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        with self._connection:
            return fn(self._connection)

    def _rollback(self) -> None:
        if self._connection.in_transaction:
            self._connection.rollback()


def _connect(path: Path, backups_dir: Path, config_dir: Path | None) -> sqlite3.Connection:
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    connection = sqlite3.connect(path)
    try:
        connection.row_factory = sqlite3.Row
        connection.enable_load_extension(True)
        sqlite_vec.load(connection)
        connection.enable_load_extension(False)
        Migrator(connection, path, backups_dir, config_dir).run()
        connection.executescript(SCHEMA)
        if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    except BaseException:
        connection.close()
        raise
    return connection
