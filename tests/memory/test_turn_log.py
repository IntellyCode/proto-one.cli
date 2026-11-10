import sqlite3

import pytest

from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.turn_log import TurnLog
from tests.contracts.samples import LEXICON_TERM, TURN_RECORD_V2
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import corrupt, count, turn


@pytest.fixture
def log(database: Database, embedder: FakeEmbedder, conversations) -> TurnLog:
    return TurnLog(database, embedder)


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


async def test_last_user_turn(log: TurnLog):
    assert await log.last_user_turn() is None
    await log.append(turn("T-1", "C-1", 1_000.0, "question", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_001.0, "answer", speaker="assistant"))
    assert (await log.last_user_turn()).turn_id == "T-1"
