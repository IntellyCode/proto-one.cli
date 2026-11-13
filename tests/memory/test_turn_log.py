import asyncio
import sqlite3
import time
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.turn_log import TurnLog
from tests.contracts.samples import LEXICON_TERM, TURN_RECORD_V2
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import add, corrupt, count, turn


@pytest.fixture
def log(database: Database, embedder: FakeEmbedder, conversations) -> TurnLog:
    return TurnLog(database, embedder)


@pytest.fixture
async def store(config: JarvisConfig, tmp_path: Path):
    config = config.model_copy(
        update={"paths": config.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    store = MemoryStore(config, EventBus(asyncio.get_running_loop()), FakeEmbedder())
    await store.open()
    await store.conversations.open("C-1", 1_000.0)
    yield store
    await store.close()


async def test_append_round_trips_and_indexes(log: TurnLog, database: Database):
    record = turn("T-1", "C-1", 1_000.0, "the weather in Munich", injected_ids=["M-1"])
    await log.append(record)
    assert await log.conversation("C-1") == [record]

    def indexes(connection):
        fts = connection.execute(
            "SELECT t.turn_id FROM turn_fts JOIN turns t ON t.rowid = turn_fts.rowid "
            "WHERE turn_fts MATCH 'munich'"
        ).fetchall()
        vec = connection.execute("SELECT turn_id FROM turn_vec").fetchall()
        return [row[0] for row in fts], [row[0] for row in vec]

    assert await database.run(indexes) == (["T-1"], ["T-1"])


async def test_recent_returns_last_n_oldest_first(log: TurnLog):
    for i in range(5):
        await log.append(turn(f"T-{i}", "C-1", 1_000.0 + i, f"turn {i}"))
    assert [t.turn_id for t in await log.recent(2)] == ["T-3", "T-4"]
    assert [t.turn_id for t in await log.recent(2, before_ts=1_003.0)] == ["T-1", "T-2"]


async def test_append_round_trips_corrections_and_humour_types(log: TurnLog, database: Database):
    await LexiconStore(database).upsert_term(LEXICON_TERM)
    await log.append(TURN_RECORD_V2)
    assert await log.get(TURN_RECORD_V2.turn_id) == TURN_RECORD_V2
    assert await log.conversation(TURN_RECORD_V2.conversation_id) == [TURN_RECORD_V2]
    assert await log.recent(1) == [TURN_RECORD_V2]

    def rows(connection):
        events = connection.execute(
            "SELECT turn_id, utterance_id, raw_span, term_id, alias_id, method, outcome "
            "FROM lexicon_events"
        ).fetchall()
        attempts = connection.execute("SELECT turn_id, type, outcome FROM humour_attempts")
        return [tuple(row) for row in events], [tuple(row) for row in attempts]

    assert await database.run(rows) == (
        [("T-1", "U-1", "nights", "L-1", "AL-1", "alias", "applied")],
        [("T-1", "understatement", None)],
    )


async def test_append_rolls_back_the_turn_with_a_failing_humour_row(
    log: TurnLog, database: Database
):
    record = turn("T-1", "C-1", 1_000.0, "ha", humour_types=["wordplay", "wordplay"])
    with pytest.raises(sqlite3.IntegrityError):
        await log.append(record)
    assert await log.get("T-1") is None


@pytest.mark.parametrize(
    ("table", "assignment"),
    [
        ("turns", "text = 'other'"),
        ("lexicon_events", "raw_span = 'other'"),
        ("humour_attempts", "type = 'other'"),
    ],
)
async def test_append_rolls_back_the_turn_with_a_row_changed_on_write(
    log: TurnLog, database: Database, table: str, assignment: str
):
    await corrupt(database, table, "INSERT", assignment)
    with pytest.raises(LostWriteError) as error:
        await log.append(TURN_RECORD_V2)
    assert error.value.table == table
    assert await log.get(TURN_RECORD_V2.turn_id) is None
    assert await count(database, table) == 0


async def test_append_raises_on_a_turn_deleted_on_write(log: TurnLog, database: Database):
    await database.run(
        lambda connection: connection.execute(
            "CREATE TEMP TRIGGER drop_turn AFTER INSERT ON turns "
            "BEGIN DELETE FROM turns WHERE rowid = NEW.rowid; END"
        )
    )
    with pytest.raises(LostWriteError) as error:
        await log.append(TURN_RECORD_V2)
    assert (error.value.table, error.value.ids) == ("turns", [TURN_RECORD_V2.turn_id])
    assert await count(database, "turns") == 0


async def test_append_round_trips_the_speaker_and_the_addressee(log: TurnLog):
    asked = turn("T-1", "C-1", 1_000.0, "who wrote it", speaker="user", person_id="P-L")
    answered = turn("T-2", "C-1", 1_001.0, "Knight", speaker="assistant", addressee_id="P-L")
    await log.append(asked)
    await log.append(answered)
    assert await log.conversation("C-1") == [asked, answered]


async def test_off_record_round_trips(log: TurnLog, database: Database):
    record = turn("T-1", "C-1", 1_000.0, "keep this between us", off_record=True)
    await log.append(record)
    assert (await log.get("T-1")).off_record is True

    def stored(connection):
        return connection.execute(
            "SELECT off_record FROM turns WHERE turn_id = 'T-1'"
        ).fetchone()[0]

    assert await database.run(stored) == 1


@pytest.mark.parametrize("assignment", ["person_id = 'P-X'", "addressee_id = 'P-X'"])
async def test_append_raises_on_a_person_column_changed_on_write(
    log: TurnLog, database: Database, assignment: str
):
    await corrupt(database, "turns", "INSERT", assignment)
    record = turn("T-1", "C-1", 1_000.0, "hello", person_id="P-L", addressee_id="P-L")
    with pytest.raises(LostWriteError) as error:
        await log.append(record)
    assert (error.value.table, error.value.ids) == ("turns", ["T-1"])
    assert await count(database, "turns") == 0


async def test_get_returns_none_for_an_absent_turn(log: TurnLog):
    assert await log.get("T-404") is None


async def test_since_filters_by_time_channel_and_speaker(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "early", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_002.0, "voice", speaker="user"))
    await log.append(turn("T-3", "C-1", 1_003.0, "typed", speaker="user", channel="text"))
    await log.append(turn("T-4", "C-1", 1_004.0, "reply", speaker="assistant"))
    await log.append(turn("T-5", "C-1", 1_005.0, "again", speaker="user"))
    assert [t.turn_id for t in await log.since(1_000.0)] == ["T-2", "T-5"]
    assert [t.turn_id for t in await log.since(1_000.0, channel="text")] == ["T-3"]
    assert [t.turn_id for t in await log.since(1_000.0, speaker="assistant")] == ["T-4"]


async def test_since_inclusive_keeps_a_turn_at_the_boundary(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "at the boundary", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_001.0, "later", speaker="user"))
    assert [t.turn_id for t in await log.since(1_000.0)] == ["T-2"]
    assert [t.turn_id for t in await log.since(1_000.0, inclusive=True)] == ["T-1", "T-2"]


async def test_last_user_turn(log: TurnLog):
    assert await log.last_user_turn() is None
    await log.append(turn("T-1", "C-1", 1_000.0, "question", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_001.0, "answer", speaker="assistant"))
    assert (await log.last_user_turn()).turn_id == "T-1"


async def test_reassign_moves_every_turn_of_the_old_id(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "one", speaker="user", person_id="PN-OLD"))
    await log.append(turn("T-2", "C-1", 1_001.0, "two", speaker="user", person_id="PN-OLD"))
    await log.append(turn("T-3", "C-1", 1_002.0, "three", speaker="user", person_id="PN-NEW"))
    assert await log.reassign("PN-OLD", "PN-NEW") == 2
    assert [record.person_id for record in await log.conversation("C-1")] == [
        "PN-NEW",
        "PN-NEW",
        "PN-NEW",
    ]


async def test_correct_persons_moves_user_turns_only(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "one", speaker="user", person_id="PN-A"))
    await log.append(
        turn("T-2", "C-1", 1_001.0, "two", speaker="assistant", person_id="PN-B")
    )
    assert await log.correct_persons({"T-1": "PN-L", "T-2": "PN-L"}) == 1
    assert (await log.get("T-1")).person_id == "PN-L"
    assert (await log.get("T-2")).person_id == "PN-B"


async def test_correct_persons_of_an_absent_turn_changes_nothing(log: TurnLog):
    assert await log.correct_persons({"T-404": "PN-L"}) == 0
    assert await log.get("T-404") is None


async def test_on_record_leaves_out_off_record_turns(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "on the record"))
    await log.append(turn("T-2", "C-1", 1_001.0, "between us", off_record=True))
    await log.append(turn("T-3", "C-1", 1_002.0, "on the record again"))
    assert [t.turn_id for t in await log.on_record("C-1")] == ["T-1", "T-3"]


async def test_answered_since_returns_assistant_turns_with_ids_after_the_mark(log: TurnLog):
    await log.append(turn("T-1", "C-1", 49.0, "question", speaker="user", injected_ids=["M-1"]))
    await log.append(
        turn("T-2", "C-1", 99.0, "first answer", speaker="assistant", injected_ids=["M-1"])
    )
    await log.append(
        turn("T-3", "C-1", 149.0, "silent answer", speaker="assistant", injected_ids=[])
    )
    await log.append(
        turn("T-4", "C-1", 199.0, "second answer", speaker="assistant", injected_ids=["M-2"])
    )
    assert [t.turn_id for t in await log.answered_since(50.0)] == ["T-2", "T-4"]
    assert [t.turn_id for t in await log.answered_since(100.0)] == ["T-4"]
    assert [t.turn_id for t in await log.answered_since(200.0)] == []


async def test_on_record_leaves_out_the_source_turns_of_a_forgotten_memory(
    log: TurnLog, repository: MemoryRepository
):
    await log.append(turn("T-1", "C-1", 1_000.0, "one"))
    await log.append(turn("T-2", "C-1", 1_001.0, "two"))
    await log.append(turn("T-3", "C-1", 1_002.0, "three"))
    [memory] = await repository.apply(
        [add("fact", "a forgotten fact", source_turn_ids=["T-2"])], "sleep_agent", "S-1"
    )
    await repository.forget(memory, time.time(), "T-9")
    assert [t.turn_id for t in await log.on_record("C-1")] == ["T-1", "T-3"]


async def test_a_restored_memory_returns_its_source_turns(
    log: TurnLog, repository: MemoryRepository
):
    await log.append(turn("T-1", "C-1", 1_000.0, "one"))
    await log.append(turn("T-2", "C-1", 1_001.0, "two"))
    await log.append(turn("T-3", "C-1", 1_002.0, "three"))
    [memory] = await repository.apply(
        [add("fact", "a forgotten fact", source_turn_ids=["T-2"])], "sleep_agent", "S-1"
    )
    await repository.forget(memory, time.time(), "T-9")
    assert [t.turn_id for t in await log.on_record("C-1")] == ["T-1", "T-3"]
    await repository.restore(memory, time.time())
    assert [t.turn_id for t in await log.on_record("C-1")] == ["T-1", "T-2", "T-3"]


async def test_since_returns_kept_turns_only(log: TurnLog, repository: MemoryRepository):
    await log.append(turn("T-1", "C-1", 1_000.0, "kept", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_001.0, "off", speaker="user", off_record=True))
    await log.append(turn("T-3", "C-1", 1_002.0, "forgotten source", speaker="user"))
    await log.append(turn("T-4", "C-1", 1_003.0, "kept again", speaker="user"))
    [memory] = await repository.apply(
        [add("fact", "a forgotten fact", source_turn_ids=["T-3"])], "sleep_agent", "S-1"
    )
    await repository.forget(memory, time.time(), "T-9")
    assert [t.turn_id for t in await log.since(999.0)] == ["T-1", "T-4"]


async def test_answered_since_returns_kept_turns_only(
    log: TurnLog, repository: MemoryRepository
):
    await log.append(
        turn("T-1", "C-1", 49.0, "kept", speaker="assistant", injected_ids=["M-1"])
    )
    await log.append(
        turn(
            "T-2",
            "C-1",
            99.0,
            "off",
            speaker="assistant",
            injected_ids=["M-2"],
            off_record=True,
        )
    )
    await log.append(
        turn("T-3", "C-1", 149.0, "forgotten source", speaker="assistant", injected_ids=["M-3"])
    )
    [memory] = await repository.apply(
        [add("fact", "a forgotten fact", source_turn_ids=["T-3"])], "sleep_agent", "S-1"
    )
    await repository.forget(memory, time.time(), "T-9")
    assert [t.turn_id for t in await log.answered_since(40.0)] == ["T-1"]


async def test_withheld_names_off_record_and_forgotten_sources(
    log: TurnLog, repository: MemoryRepository
):
    await log.append(turn("T-1", "C-1", 1_000.0, "kept"))
    await log.append(turn("T-2", "C-1", 1_001.0, "off", off_record=True))
    await log.append(turn("T-3", "C-1", 1_002.0, "forgotten source"))
    [memory] = await repository.apply(
        [add("fact", "a forgotten fact", source_turn_ids=["T-3"])], "sleep_agent", "S-1"
    )
    await repository.forget(memory, time.time(), "T-9")
    assert await log.withheld(["T-1", "T-2", "T-3", "T-404"]) == {"T-2", "T-3"}


async def test_withheld_of_an_empty_list_is_empty(log: TurnLog):
    assert await log.withheld([]) == set()


async def test_set_off_record_marks_the_turn_once(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "on the record"))
    assert await log.set_off_record("T-1") is True
    assert await log.set_off_record("T-1") is False
    assert (await log.get("T-1")).off_record is True


async def test_conversation_returns_the_turns_in_start_order_after_appends(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "one"))
    await log.append(turn("T-2", "C-1", 1_002.0, "two"))
    await log.append(turn("T-3", "C-1", 1_001.0, "three"))
    assert [t.turn_id for t in await log.conversation("C-1")] == ["T-1", "T-3", "T-2"]
    await log.append(turn("T-4", "C-1", 1_001.0, "four"))
    assert [t.turn_id for t in await log.conversation("C-1")] == ["T-1", "T-3", "T-4", "T-2"]


async def test_correct_persons_shows_in_the_next_read(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "one", speaker="user", person_id="PN-A"))
    assert [t.person_id for t in await log.conversation("C-1")] == ["PN-A"]
    await log.correct_persons({"T-1": "PN-L"})
    assert [t.person_id for t in await log.conversation("C-1")] == ["PN-L"]


async def test_reassign_shows_in_the_next_read(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "one", speaker="user", person_id="PN-OLD"))
    assert [t.person_id for t in await log.conversation("C-1")] == ["PN-OLD"]
    await log.reassign("PN-OLD", "PN-NEW")
    assert [t.person_id for t in await log.conversation("C-1")] == ["PN-NEW"]


async def test_set_off_record_shows_in_the_next_read(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "between us"))
    assert [t.off_record for t in await log.conversation("C-1")] == [False]
    await log.set_off_record("T-1")
    assert [t.off_record for t in await log.conversation("C-1")] == [True]


async def test_a_rolled_back_pass_leaves_the_persons_unchanged(store: MemoryStore):
    await store.turns.append(
        turn("T-1", "C-1", 1_000.0, "one", speaker="user", person_id="PN-A")
    )
    assert [t.person_id for t in await store.turns.conversation("C-1")] == ["PN-A"]
    with pytest.raises(RuntimeError):
        async with store.pass_scope("C-1", None) as scope:
            await scope.correct_speakers({"T-1": "PN-L"})
            assert [t.person_id for t in await store.turns.conversation("C-1")] == ["PN-L"]
            raise RuntimeError("pass failed")
    assert [t.person_id for t in await store.turns.conversation("C-1")] == ["PN-A"]


def counted(database: Database, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls = [0]
    run = database.run

    async def counting(fn):
        calls[0] += 1
        return await run(fn)

    monkeypatch.setattr(database, "run", counting)
    return calls


async def test_a_second_read_queries_the_database_once(
    log: TurnLog, database: Database, monkeypatch: pytest.MonkeyPatch
):
    await log.append(turn("T-1", "C-1", 1_000.0, "one"))
    calls = counted(database, monkeypatch)
    first = await log.conversation("C-1")
    second = await log.conversation("C-1")
    assert (first, second, calls[0]) == (second, first, 1)
    second.clear()
    assert [t.turn_id for t in await log.conversation("C-1")] == ["T-1"]


async def test_a_read_inside_a_pass_goes_to_the_database(
    store: MemoryStore, monkeypatch: pytest.MonkeyPatch
):
    await store.turns.append(turn("T-1", "C-1", 1_000.0, "one"))
    await store.turns.conversation("C-1")
    calls = counted(store.database, monkeypatch)
    async with store.pass_scope("C-1", None):
        await store.turns.conversation("C-1")
        await store.turns.conversation("C-1")
        assert calls[0] == 2


async def test_a_cached_read_equals_a_fresh_read_on_every_field(
    log: TurnLog, database: Database, embedder: FakeEmbedder
):
    await LexiconStore(database).upsert_term(LEXICON_TERM)
    cid = TURN_RECORD_V2.conversation_id
    await log.append(turn("T-0", cid, TURN_RECORD_V2.t_start - 10.0, "first", speaker="user"))
    await log.conversation(cid)
    await log.append(
        TURN_RECORD_V2.model_copy(
            update={
                "interrupted_clause_index": 1,
                "interrupted_clause_text": "cut",
                "humour_clause_indices": [0],
                "corrections": [
                    correction.model_copy(update={"start": 1, "end": 4})
                    for correction in TURN_RECORD_V2.corrections
                ],
            }
        )
    )
    assert await log.conversation(cid) == await TurnLog(database, embedder).conversation(cid)


async def test_a_rolled_back_append_leaves_the_cache(store: MemoryStore):
    await store.turns.append(turn("T-1", "C-1", 1_000.0, "one"))
    await store.turns.conversation("C-1")
    with pytest.raises(RuntimeError):
        async with store.pass_scope("C-1", None):
            await store.turns.append(turn("T-2", "C-1", 1_001.0, "two"))
            raise RuntimeError("pass failed")
    assert [t.turn_id for t in await store.turns.conversation("C-1")] == ["T-1"]
