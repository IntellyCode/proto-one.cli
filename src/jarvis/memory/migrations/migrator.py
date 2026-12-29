import os
import sqlite3
import time
from pathlib import Path

from loguru import logger

from jarvis.memory.migrations import to_19, to_20
from jarvis.memory.migrations.migration_error import MigrationError

STEPS = ((19, to_19.run), (20, to_20.run))
"""Each step with the version it leaves the file at, in order."""

SCHEMA_VERSION = STEPS[-1][0]
SCHEMA = (Path(__file__).parents[1] / "schema.sql").read_text()

SNAPSHOT_NAME = "jarvis-v{version}-%Y%m%dT%H%M%SZ.db"


class Migrator:
    """Brings a database file to `SCHEMA_VERSION`; a file without tables gets the present schema.

    An older file is first copied to `<backups_dir>/jarvis-v<version>-<UTC>.db` through the SQLite
    backup API, with every table's row count checked in the copy, and the snapshot stays once a step
    has committed; a run whose first step fails removes it, the file being as it was.
    Each step of `STEPS` above the file's version then runs in its own transaction, which also
    writes the new version after a foreign-key check, so a failing step leaves the file whole at
    the version before it. After an upgrade, and while a file is more than a quarter free pages,
    `VACUUM` compacts it. The
    backups directory is created with mode 0o700 and each snapshot with mode 0o600.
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
        """Creates or upgrades the file.

        Raises:
            MigrationError: A check of a step or of the snapshot fails; the step rolls back.
            RuntimeError: The file is at a version above `SCHEMA_VERSION`; it stays untouched.
        """
        version = self._version()
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"{self._path} is at schema version {version}, above {SCHEMA_VERSION}"
            )
        tables = self._tables()
        if not tables:
            self._create()
            return
        upgrade = version < SCHEMA_VERSION
        if upgrade:
            self._upgrade(version, "memories" in tables)
        self._compact(upgrade)

    def _upgrade(self, version: int, has_memories: bool) -> None:
        snapshot = self._snapshot(max(version, 1))
        # A file without `memories` is a version-19 install whose first schema write stopped.
        if not has_memories:
            version = max(version, 19)
        self._connection.execute("PRAGMA foreign_keys = OFF")
        stepped = False
        try:
            for target, step in STEPS:
                if version < target:
                    self._step(target, step, version)
                    version, stepped = target, True
        except BaseException:
            if not stepped:
                snapshot.unlink()
            raise
        finally:
            self._connection.execute("PRAGMA foreign_keys = ON")
        logger.info("Migrated {} to schema version {}; snapshot {}", self._path, version, snapshot)

    def _step(self, target: int, step, version: int) -> None:
        connection = self._connection
        connection.execute("BEGIN")
        try:
            step(connection, version, self._path.parent, self._config_dir)
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise MigrationError(violations[0][0], 0, len(violations))
            connection.execute(f"PRAGMA user_version = {target}")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise

    def _create(self) -> None:
        self._connection.executescript(
            f"BEGIN;\n{SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;"
        )

    def _compact(self, upgraded: bool) -> None:
        """Returns the space of dropped data to the disk; a failure waits for the next open."""
        connection = self._connection
        pages = connection.execute("PRAGMA page_count").fetchone()[0]
        free = connection.execute("PRAGMA freelist_count").fetchone()[0]
        if not upgraded and free * 4 <= pages:
            return
        try:
            connection.execute("VACUUM")
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.OperationalError as error:
            logger.warning("Compacting {} failed, the next start retries: {}", self._path, error)

    def _version(self) -> int:
        return self._connection.execute("PRAGMA user_version").fetchone()[0]

    def _tables(self) -> set[str]:
        rows = self._connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        return {row[0] for row in rows.fetchall()}

    def _snapshot(self, version: int) -> Path:
        self._backups_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = time.strftime(SNAPSHOT_NAME.format(version=version), time.gmtime())
        path = self._backups_dir / name
        number = 1
        while path.exists():
            number += 1
            path = self._backups_dir / f"{Path(name).stem}-{number}.db"
        partial = path.with_suffix(".partial")
        partial.unlink(missing_ok=True)
        os.close(os.open(partial, os.O_CREAT | os.O_WRONLY, 0o600))
        source = _counts(self._connection)
        target = sqlite3.connect(partial)
        try:
            self._connection.backup(target)
            copied = _counts(target)
        finally:
            target.close()
        for table, n in source.items():
            if copied.get(table) != n:
                raise MigrationError(table, n, copied.get(table, 0))
        os.replace(partial, path)
        logger.info("Snapshot {} holds {} tables with equal row counts", path, len(copied))
        return path


def _counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "AND sql NOT LIKE 'CREATE VIRTUAL TABLE%'"
    ).fetchall()
    return {
        name: connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        for (name,) in names
    }
