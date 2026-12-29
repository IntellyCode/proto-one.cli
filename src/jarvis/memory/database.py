import asyncio
import os
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from loguru import logger

from jarvis.memory.migrations import Migrator

PRAGMAS = "PRAGMA journal_mode = WAL;\nPRAGMA foreign_keys = ON;\n"


class Database:
    """The SQLite connection and the single `db` thread that runs every statement on it.

    The connection runs in WAL mode with foreign keys on and returns rows as `sqlite3.Row`.
    """

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="db")
        self._connection: sqlite3.Connection | None = None

    async def open(
        self, path: Path, backups_dir: Path | None = None, config_dir: Path | None = None
    ) -> None:
        """Opens the database file at `path` on the db thread; `Migrator` creates or upgrades it.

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

    async def run[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Runs `fn` on the db thread inside one transaction and returns its result.

        The transaction commits when `fn` returns and rolls back when it raises.
        """
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._transaction, fn)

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


def _casefold(text: str) -> str:
    return text.casefold()


def _connect(path: Path, backups_dir: Path, config_dir: Path | None) -> sqlite3.Connection:
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    connection = sqlite3.connect(path)
    connection.create_function("casefold", 1, _casefold, deterministic=True)
    try:
        connection.row_factory = sqlite3.Row
        Migrator(connection, path, backups_dir, config_dir).run()
        connection.executescript(PRAGMAS)
    except BaseException:
        connection.close()
        raise
    return connection
