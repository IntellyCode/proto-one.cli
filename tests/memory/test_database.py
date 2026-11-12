import asyncio
import re
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from jarvis.memory import database as database_module
from jarvis.memory import migrator
from jarvis.memory.database import SCHEMA, Database

ROOT = Path(__file__).parents[2]
ARCHITECTURE = ROOT / "docs" / "ARCHITECTURE.md"
PERSONALITY = ROOT / "research" / "notes" / "personality_v2.md"


def statements(sql: str) -> list[str]:
    """Returns the statements of `sql` in order, in one canonical spelling, each `IF NOT EXISTS`."""
    sql = re.sub(r"--[^\n]*", "", sql)
    sql = re.sub(r"\s*([(),])\s*", r"\1", re.sub(r"\s+", " ", sql))
    return [
        re.sub(r"^CREATE (TABLE|INDEX) (?!IF NOT EXISTS)", r"CREATE \1 IF NOT EXISTS ", statement)
        for statement in (part.strip() for part in sql.split(";"))
        if statement
    ]


def test_schema_equals_architecture_section_4_2_at_version_7():
    section = re.search(r"### 4\.2 (.*?)### 4\.3", ARCHITECTURE.read_text(), re.S).group(1)
    people, lexicon, humour, round_1 = re.findall(r"```sql\n(.*?)```", section, re.S)
    notes = re.search(r"### R3\.(.*?)### R5\.", PERSONALITY.read_text(), re.S).group(1)
    changes = section.split("The round-1 tables below carry")[1].split("New tables:")[0]
    expected = set(statements(round_1))
    for table, gains in re.findall(r"`(\w+)`\s+gains\s+(.*?);", changes, re.S):
        columns = [column for column in re.findall(r"`([^`]+)`", gains) if " " in column]
        [old] = [s for s in expected if s.startswith(f"CREATE TABLE IF NOT EXISTS {table}(")]
        new = old[:-1] + "," + ",".join(statements(";".join(columns))) + ")"
        expected = expected - {old} | {new}
    kinds = re.search(r"`memories\.kind` adds `([^`]+)`", changes).group(1)
    [memories] = [s for s in expected if s.startswith("CREATE TABLE IF NOT EXISTS memories(")]
    widened = memories.replace("'sleep_log')", f"'sleep_log',{kinds})")
    index = re.search(r"`(CREATE INDEX memories_gist_page[^`]*)`", changes, re.S).group(1)
    expected = expected - {memories} | {widened, *statements(index)}
    for sql in [lexicon, humour, *re.findall(r"```sql\n(.*?)```", notes, re.S)]:
        expected |= set(statements(sql))
    for table, column in migrator.ADDED_COLUMNS_V3:
        [old] = [s for s in expected if s.startswith(f"CREATE TABLE IF NOT EXISTS {table}(")]
        expected = expected - {old} | {old[:-1] + "," + statements(column)[0] + ")"}
    for table, column in migrator.ADDED_COLUMNS_V6:
        [old] = [s for s in expected if s.startswith(f"CREATE TABLE IF NOT EXISTS {table}(")]
        expected = expected - {old} | {old[:-1] + "," + statements(column)[0] + ")"}
    [turns] = [s for s in expected if s.startswith("CREATE TABLE IF NOT EXISTS turns(")]
    mode = re.search(r"`turns\.end_of_turn_mode` adds `([^`]+)`", section).group(1)
    source = re.search(r"`turns\.bridge_source` drops `([^`]+)`", section).group(1)
    changed = turns.replace("'barge_in')", f"'barge_in',{mode})").replace(f"{source},", "")
    expected = expected - {turns} | {changed}
    expected |= set(statements(people))
    expected |= set(statements(f"{migrator.THOUGHTS_TABLE_V6};{migrator.THOUGHTS_INDEX_V6}"))
    assert set(statements(SCHEMA)) == expected


async def test_open_sets_wal_foreign_keys_and_sqlite_vec(database: Database):
    def pragmas(connection: sqlite3.Connection):
        return (
            connection.execute("PRAGMA journal_mode").fetchone()[0],
            connection.execute("PRAGMA foreign_keys").fetchone()[0],
            connection.execute("SELECT vec_version()").fetchone()[0],
        )

    assert await database.run(pragmas) == ("wal", 1, "v0.1.9")


async def test_schema_applies_twice(tmp_path: Path):
    for _ in range(2):
        database = Database()
        await database.open(tmp_path / "jarvis.db")
        await database.run(lambda connection: connection.executescript(SCHEMA))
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
    assert database._scope is None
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
