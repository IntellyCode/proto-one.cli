import asyncio
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.memory.database import Database
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.turn_log import TurnLog
from tests.contracts.samples import LEXICON_TERM, TURN_RECORD_V2
from tests.memory.samples import turn


@pytest.fixture
def log(database: Database, conversations) -> TurnLog:
    return TurnLog(database)


@pytest.fixture
async def store(config: JarvisConfig, tmp_path: Path):
    config = config.model_copy(
        update={"paths": config.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    store = MemoryStore(config, EventBus(asyncio.get_running_loop()))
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
        return [row[0] for row in fts]

    assert await database.run(indexes) == ["T-1"]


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


async def test_append_round_trips_the_source_and_the_opener(log: TurnLog):
    reply = turn("T-1", "C-1", 1_000.0, "Right, the weather", source="interjection")
    reply = reply.model_copy(update={"opener_text": "Right,"})
    await log.append(reply)
    assert await log.get("T-1") == reply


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
        return connection.execute("SELECT off_record FROM turns WHERE turn_id = 'T-1'").fetchone()[
            0
        ]

    assert await database.run(stored) == 1


async def test_since_filters_by_time_channel_and_speaker(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "early", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_002.0, "voice", speaker="user"))
    await log.append(turn("T-3", "C-1", 1_003.0, "typed", speaker="user", channel="text"))
    await log.append(turn("T-4", "C-1", 1_004.0, "reply", speaker="assistant"))
    await log.append(turn("T-5", "C-1", 1_005.0, "again", speaker="user"))
    assert [t.turn_id for t in await log.since(1_000.0)] == ["T-2", "T-5"]
    assert [t.turn_id for t in await log.since(1_000.0, channel="text")] == ["T-3"]
    assert [t.turn_id for t in await log.since(1_000.0, speaker="assistant")] == ["T-4"]


async def test_after_returns_the_latest_kept_turns_of_every_speaker_in_start_order(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "early", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_001.0, "voice", speaker="user"))
    await log.append(turn("T-3", "C-1", 1_002.0, "secret", speaker="user", off_record=True))
    await log.append(turn("T-4", "C-1", 1_003.0, "reply", speaker="assistant"))
    await log.append(turn("T-5", "C-1", 1_004.0, "typed", speaker="user", channel="text"))
    assert [t.turn_id for t in await log.after(1_000.0, 10)] == ["T-2", "T-4", "T-5"]
    assert [t.turn_id for t in await log.after(1_000.0, 2)] == ["T-4", "T-5"]


async def test_earliest_after_returns_the_first_kept_turns_in_start_order(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "early", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_001.0, "voice", speaker="user"))
    await log.append(turn("T-3", "C-1", 1_002.0, "secret", speaker="user", off_record=True))
    await log.append(turn("T-4", "C-1", 1_003.0, "reply", speaker="assistant"))
    await log.append(turn("T-5", "C-1", 1_004.0, "typed", speaker="user", channel="text"))
    assert [t.turn_id for t in await log.earliest_after(1_000.0, 10)] == ["T-2", "T-4", "T-5"]
    assert [t.turn_id for t in await log.earliest_after(1_000.0, 2)] == ["T-2", "T-4"]
    assert [t.turn_id for t in await log.earliest_after(1_003.0, 2)] == ["T-5"]


async def test_last_user_turn(log: TurnLog):
    assert await log.last_user_turn() is None
    await log.append(turn("T-1", "C-1", 1_000.0, "question", speaker="user"))
    await log.append(turn("T-2", "C-1", 1_001.0, "answer", speaker="assistant"))
    assert (await log.last_user_turn()).turn_id == "T-1"


async def test_correct_persons_moves_user_turns_only(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "one", speaker="user", person_id="PN-A"))
    await log.append(turn("T-2", "C-1", 1_001.0, "two", speaker="assistant", person_id="PN-B"))
    assert await log.correct_persons({"T-1": "PN-L", "T-2": "PN-L"}) == 1
    assert (await log.get("T-1")).person_id == "PN-L"
    assert (await log.get("T-2")).person_id == "PN-B"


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


async def test_a_cached_read_equals_a_fresh_read_on_every_field(log: TurnLog, database: Database):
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
    assert await log.conversation(cid) == await TurnLog(database).conversation(cid)


async def test_an_off_record_span_marks_every_turn_appended_to_its_conversation(log: TurnLog):
    log.begin_off_record("C-1")
    await log.append(turn("T-1", "C-1", 1_000.0, "between us"))
    await log.append(turn("T-2", "C-2", 1_001.0, "another conversation"))
    assert log.off_record_in("C-1") and not log.off_record_in("C-2")
    assert [(await log.get(t)).off_record for t in ("T-1", "T-2")] == [True, False]
    log.end_off_record()
    await log.append(turn("T-3", "C-1", 1_002.0, "on the record again"))
    assert (await log.get("T-3")).off_record is False
