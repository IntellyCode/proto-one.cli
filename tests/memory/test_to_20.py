import shutil
import sqlite3
from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.intentions.intention_store import IntentionStore
from jarvis.lexicon import Lexicon
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory import MemoryStore
from jarvis.memory import database as database_module
from jarvis.memory.database import Database
from jarvis.memory.migrations import migrator, to_20
from jarvis.personality.owner_name import OwnerName
from tests.lexicon.samples import final
from tests.memory import version_19
from tests.memory.version_19 import NOW


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("version_19") / "jarvis.db"
    version_19.build(path)
    return path


@pytest.fixture
def data(tmp_path: Path, built: Path) -> Path:
    folder = tmp_path / "data"
    folder.mkdir()
    shutil.copy(built, folder / "jarvis.db")
    return folder


@pytest.fixture
def config(base_config: JarvisConfig, data: Path) -> JarvisConfig:
    paths = base_config.paths.model_copy(update={"data_dir": data})
    return base_config.model_copy(update={"paths": paths})


@pytest.fixture
async def store(config: JarvisConfig):
    store = MemoryStore(config)
    await store.open()
    yield store
    await store.close()


def rows(path: Path, sql: str) -> list[tuple]:
    connection = sqlite3.connect(path)
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


def dump(path: Path) -> dict[str, list[tuple]]:
    """Returns every row of every table that reads without an extension."""
    names = rows(
        path,
        "SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE "
        "'CREATE VIRTUAL TABLE%'",
    )
    return {name: rows(path, f'SELECT * FROM "{name}"') for (name,) in names}


def shape(path: Path) -> dict[str, tuple]:
    """Returns each table's columns, indexes and SQL."""
    found = rows(path, "SELECT type, name, sql FROM sqlite_master WHERE name != 'sqlite_sequence'")
    return {
        name: (
            kind,
            " ".join((sql or "").replace('"', "").replace("IF NOT EXISTS ", "").split()),
            rows(path, f"PRAGMA table_info({name})") if kind == "table" else [],
        )
        for kind, name, sql in found
    }


async def open_and_close(path: Path) -> None:
    database = Database()
    await database.open(path, path.parent / "backups")
    await database.close()


KEPT_COUNTS = ("conversations", "turns", "exchange_summaries", "sdk_runs")


async def test_the_upgrade_keeps_every_row_and_text(built: Path, data: Path, store: MemoryStore):
    after = data / "jarvis.db"
    for table in KEPT_COUNTS:
        count = f"SELECT COUNT(*) FROM {table}"
        assert rows(after, count) == rows(built, count), table
    texts = "SELECT turn_id, text FROM turns WHERE turn_id != 'T-000003' ORDER BY rowid"
    assert rows(after, texts) == rows(built, texts)
    assert rows(after, "SELECT text FROM turns WHERE turn_id = 'T-000003'") == [
        ("One moment. invented sentence 3 about the lease",)
    ]
    for table in ("exchange_summaries", "sdk_runs"):
        assert rows(after, f"SELECT * FROM {table}") == rows(built, f"SELECT * FROM {table}")
    in_use = "SELECT * FROM kv WHERE key != 'owner.name' AND key NOT GLOB 'heartbeat.*'"
    assert rows(after, in_use) == rows(built, in_use)
    assert rows(after, "SELECT * FROM kv WHERE key GLOB 'heartbeat.*'") == []
    assert rows(after, "PRAGMA user_version") == [(20,)]
    assert rows(after, "PRAGMA foreign_key_check") == []
    assert rows(after, "PRAGMA integrity_check") == [("ok",)]


async def test_the_upgraded_file_has_the_shape_of_a_new_one(
    tmp_path: Path, data: Path, store: MemoryStore
):
    fresh = tmp_path / "fresh" / "jarvis.db"
    fresh.parent.mkdir()
    await open_and_close(fresh)
    assert shape(data / "jarvis.db") == shape(fresh)
    assert not (fresh.parent / "backups").exists()


@pytest.mark.parametrize("fixture", ["version_1_database", "version_2_database"])
async def test_an_old_file_reaches_the_shape_of_a_new_one(
    tmp_path: Path, fixture: str, request: pytest.FixtureRequest
):
    old, fresh = tmp_path / "old" / "jarvis.db", tmp_path / "fresh" / "jarvis.db"
    old.parent.mkdir()
    fresh.parent.mkdir()
    shutil.copy(request.getfixturevalue(fixture), old)
    await open_and_close(old)
    await open_and_close(fresh)
    assert shape(old) == shape(fresh)
    assert rows(old, "SELECT text FROM turns WHERE turn_id = 'T-1'") == [("where does Alex live",)]
    assert rows(old, "SELECT key FROM notices WHERE told_ts IS NOT NULL") == [("K-1",)]


async def test_the_snapshot_holds_the_old_file(built: Path, data: Path, store: MemoryStore):
    [snapshot] = (data / "backups").iterdir()
    assert snapshot.name.startswith("jarvis-v19-")
    assert dump(snapshot) == dump(built)


async def test_a_second_start_migrates_nothing(data: Path, config: JarvisConfig):
    first = MemoryStore(config)
    await first.open()
    await first.close()
    before = dump(data / "jarvis.db")
    second = MemoryStore(config)
    await second.open()
    await second.close()
    assert dump(data / "jarvis.db") == before
    assert len(list((data / "backups").iterdir())) == 1


async def test_reminders_stay_open_and_only_clock_ones_fire(store: MemoryStore):
    intentions = IntentionStore(store.database)
    assert [(i.intention_id, i.text) for i in await intentions.open()] == [
        ("I-open", "call the lease office"),
        ("I-later", "water the plants"),
        ("I-cue", "bring the folder (when the grant comes up)"),
        ("I-night", "read about ambiguity"),
    ]
    assert [i.intention_id for i in await intentions.due(NOW + 200)] == ["I-open"]


async def test_the_reflector_reads_exactly_what_it_had_yet_to_read(store: MemoryStore):
    position = float(await store.kv.get("memory_pass.last_ts"))
    unread = await store.turns.earliest_after(position, 1000)
    assert [turn.turn_id for turn in unread] == [f"T-{i:06d}" for i in range(41, 90) if i % 31 != 7]
    assert await store.kv.get("memory_pass.intention.lease") == "I-open"
    assert [row for row, _ in await store.exchanges.after(2)] == [3]


async def test_told_notices_stay_told_and_waiting_ones_wait(store: MemoryStore):
    waiting = await store.notices.waiting()
    assert [(n.key, n.kind, n.expires_ts) for n in waiting] == [
        ("N-wait", "status", None),
        ("N-lapse", "session", NOW + 3),
    ]
    keys = ["N-wait", "N-told", "N-both", "K-told", "K-refused"]
    assert await store.notices.told_keys(keys) == {"N-told", "N-both", "K-told"}


async def test_forgotten_turns_are_off_the_record(data: Path, store: MemoryStore):
    marked = {
        turn_id
        for (turn_id,) in rows(data / "jarvis.db", "SELECT turn_id FROM turns WHERE off_record")
    }
    assert marked == {"T-000002", "T-000004", "T-000007", "T-000038", "T-000069"}


async def test_corrections_and_the_owner_name_survive(store: MemoryStore):
    [turn] = [t for t in await store.turns.conversation("C-00000") if t.corrections]
    assert [(c.raw_span, c.term, c.method, c.cost) for c in turn.corrections] == [
        ("nigh tian", "Knightian", "alias", 0.0),
        ("Jilbo", "Gilboa", "fuzzy", 0.2),
    ]
    owner = OwnerName(store.kv)
    await owner.load()
    assert owner.name == "Alex Moreau"


async def test_the_lexicon_files_correct_as_the_tables_did(
    data: Path, config: JarvisConfig, store: MemoryStore, tmp_path: Path
):
    lexicon = Lexicon(data, config.lexicon, OrdinaryWords(tmp_path / "models"))
    await lexicon.start()
    heard = {
        "Jarba": "Jarvis",
        "Jervis": "Jervis",
        "nigh tian": "Knightian",
        "Bilboa": "Gilboa",
        "Mukkers": "Mukherjee",
        "Mukherjee": "Mukherjee",
        "Gilbert": "Gilbert",
        "Gilbow": "Gilbow",
    }
    assert {text: lexicon.matcher.correct(final(text)).text for text in heard} == heard
    assert "Jilbo" not in (data / "lexicon.yaml").read_text()
    assert (data / "lexicon_known.txt").read_text() == "Gilbert\nMukherjee\nGilbow\n"


async def test_an_alias_another_term_blocks_stays_as_heard(
    data: Path, config: JarvisConfig, tmp_path: Path
):
    connection = sqlite3.connect(data / "jarvis.db")
    with connection:
        for term_id, term in (("LA", "Aaronsen"), ("LZ", "Zonar")):
            connection.execute(
                "INSERT INTO lexicon_terms (term_id, person_id, term, kind, source, state, "
                "created_ts) VALUES (?, 'shared', ?, 'name', 'wiki', 'active', 1)",
                (term_id, term),
            )
        for alias_id, term_id, state in (("AA", "LA", "blocked"), ("AZ", "LZ", "active")):
            connection.execute(
                "INSERT INTO lexicon_aliases (alias_id, term_id, person_id, alias, state, "
                "confidence, created_ts) VALUES (?, ?, 'owner', 'quorble', ?, 1, 1)",
                (alias_id, term_id, state),
            )
    connection.close()
    store = MemoryStore(config)
    await store.open()
    await store.close()
    lexicon = Lexicon(data, config.lexicon, OrdinaryWords(tmp_path / "models"))
    await lexicon.start()
    assert lexicon.matcher.correct(final("quorble")).text == "quorble"


def broken(*args, **kwargs):
    raise sqlite3.OperationalError("injected")


@pytest.mark.parametrize(
    ("target", "name", "value"),
    [
        (to_20, "_write_lexicon", broken),
        (to_20, "_drop_the_rest", broken),
        (to_20, "COPY_TURNS", "INSERT INTO turns SELECT * FROM absent"),
    ],
    ids=["before the files", "between the files and the commit", "during the copy"],
)
async def test_a_failed_step_leaves_version_19_whole_and_the_next_start_finishes(
    built: Path, data: Path, config: JarvisConfig, target, name: str, value
):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(target, name, value)
        with pytest.raises(sqlite3.OperationalError):
            await MemoryStore(config).open()
    path = data / "jarvis.db"
    assert rows(path, "PRAGMA user_version") == [(19,)]
    assert dump(path) == dump(built)
    assert list((data / "backups").iterdir()) == []
    store = MemoryStore(config)
    await store.open()
    await store.close()
    assert rows(path, "PRAGMA user_version") == [(20,)]
    assert rows(path, "SELECT COUNT(*) FROM turns") == [(90,)]
    assert (data / "lexicon.yaml").is_file()


class FailingVersionWrite(sqlite3.Connection):
    """A connection whose write of version 20 fails."""

    def execute(self, sql, *args):
        """Raises on the write of version 20 and runs any other statement."""
        if sql == "PRAGMA user_version = 20":
            raise sqlite3.OperationalError("injected")
        return super().execute(sql, *args)


async def test_a_failed_version_write_takes_the_whole_step_with_it(
    built: Path, data: Path, config: JarvisConfig
):
    connect = sqlite3.connect
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            database_module.sqlite3,
            "connect",
            lambda path, **kwargs: connect(path, factory=FailingVersionWrite, **kwargs),
        )
        with pytest.raises(sqlite3.OperationalError):
            await MemoryStore(config).open()
    path = data / "jarvis.db"
    assert rows(path, "PRAGMA user_version") == [(19,)]
    assert dump(path) == dump(built)


async def test_a_stop_before_the_vacuum_leaves_version_20_and_the_next_start_compacts(
    data: Path, config: JarvisConfig
):
    path = data / "jarvis.db"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(migrator.Migrator, "_compact", broken)
        with pytest.raises(sqlite3.OperationalError):
            await MemoryStore(config).open()
    assert rows(path, "PRAGMA user_version") == [(20,)]
    [(free,)] = rows(path, "PRAGMA freelist_count")
    store = MemoryStore(config)
    await store.open()
    await store.close()
    assert free > 0
    assert rows(path, "PRAGMA freelist_count") == [(0,)]


async def test_a_lexicon_file_found_at_the_upgrade_is_kept_under_a_dated_name(
    data: Path, config: JarvisConfig
):
    (data / "lexicon.yaml").write_text("# mine\n- term: Zonar\n")
    (data / "lexicon_known.txt").write_text("Quarbel\n")
    store = MemoryStore(config)
    await store.open()
    await store.close()
    [kept] = data.glob("lexicon-2*.yaml")
    assert kept.read_text() == "# mine\n- term: Zonar\n"
    [known] = data.glob("lexicon_known-2*.txt")
    assert known.read_text() == "Quarbel\n"
    assert (data / "lexicon.yaml").read_text().startswith("# ")


async def test_a_newer_file_is_refused_untouched(data: Path, config: JarvisConfig):
    connection = sqlite3.connect(data / "jarvis.db")
    connection.execute("PRAGMA user_version = 21")
    connection.close()
    with pytest.raises(RuntimeError, match="is at schema version 21, above 20"):
        await MemoryStore(config).open()
    assert not (data / "backups").exists()
