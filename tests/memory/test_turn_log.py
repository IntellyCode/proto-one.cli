from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.memory.database import Database
from jarvis.memory.turn_log import TurnLog
from tests.contracts.samples import TURN_RECORD_V2
from tests.memory.samples import turn


@pytest.fixture
def log(database: Database, conversations) -> TurnLog:
    return TurnLog(database)


@pytest.fixture
async def store(config: JarvisConfig, tmp_path: Path):
    config = config.model_copy(
        update={"paths": config.paths.model_copy(update={"data_dir": tmp_path / "data"})}
    )
    store = MemoryStore(config)
    await store.open()
    await store.conversations.open("C-1", 1_000.0)
    yield store
    await store.close()


async def test_append_round_trips(log: TurnLog):
    record = turn("T-1", "C-1", 1_000.0, "the weather in Munich")
    await log.append(record)
    assert await log.conversation("C-1") == [record]


async def test_recent_returns_last_n_oldest_first(log: TurnLog):
    for i in range(5):
        await log.append(turn(f"T-{i}", "C-1", 1_000.0 + i, f"turn {i}"))
    assert [t.turn_id for t in await log.recent(2)] == ["T-3", "T-4"]
    assert [t.turn_id for t in await log.recent(2, before_ts=1_003.0)] == ["T-1", "T-2"]


async def test_append_round_trips_corrections(log: TurnLog):
    await log.append(TURN_RECORD_V2)
    assert await log.get(TURN_RECORD_V2.turn_id) == TURN_RECORD_V2
    assert await log.conversation(TURN_RECORD_V2.conversation_id) == [TURN_RECORD_V2]
    assert await log.recent(1) == [TURN_RECORD_V2]


async def test_append_round_trips_the_source_and_the_opener(log: TurnLog):
    reply = turn("T-1", "C-1", 1_000.0, "Right, the weather", source="interjection")
    reply = reply.model_copy(update={"opener_text": "Right,"})
    await log.append(reply)
    assert await log.get("T-1") == reply


async def test_off_record_round_trips(log: TurnLog, database: Database):
    record = turn("T-1", "C-1", 1_000.0, "keep this between us", off_record=True)
    await log.append(record)
    assert (await log.get("T-1")).off_record is True

    def stored(connection):
        return connection.execute("SELECT off_record FROM turns WHERE turn_id = 'T-1'").fetchone()[
            0
        ]

    assert await database.run(stored) == 1


async def test_earliest_after_returns_the_first_turns_on_the_record_in_start_order(log: TurnLog):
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


async def test_a_cached_read_equals_a_fresh_read_on_every_field(log: TurnLog, database: Database):
    cid = TURN_RECORD_V2.conversation_id
    await log.append(turn("T-0", cid, TURN_RECORD_V2.t_start - 10.0, "first", speaker="user"))
    await log.conversation(cid)
    await log.append(
        TURN_RECORD_V2.model_copy(
            update={
                "corrections": [
                    correction.model_copy(update={"start": 1, "end": 4})
                    for correction in TURN_RECORD_V2.corrections
                ],
            }
        )
    )
    assert await log.conversation(cid) == await TurnLog(database).conversation(cid)


async def test_an_off_record_span_marks_every_turn_appended_to_its_conversation(
    log: TurnLog, database: Database
):
    await log.begin_off_record("C-1")
    await log.append(turn("T-1", "C-1", 1_000.0, "between us"))
    await log.append(turn("T-2", "C-2", 1_001.0, "another conversation"))
    restarted = TurnLog(database)
    assert await restarted.off_record_in("C-1") and not await restarted.off_record_in("C-2")
    assert [(await log.get(t)).off_record for t in ("T-1", "T-2")] == [True, False]
    await restarted.end_off_record("C-1")
    await log.append(turn("T-3", "C-1", 1_002.0, "on the record again"))
    assert (await log.get("T-3")).off_record is False


async def test_between_returns_the_turns_on_the_record_from_start_up_to_end(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "early"))
    await log.append(turn("T-2", "C-1", 1_001.0, "inside"))
    await log.append(turn("T-3", "C-1", 1_002.0, "secret", off_record=True))
    await log.append(turn("T-4", "C-1", 1_003.0, "end"))
    assert [t.turn_id for t in await log.between(1_000.5, 1_003.0)] == ["T-2"]
    assert [t.turn_id for t in await log.between(1_000.0, 1_004.0)] == ["T-1", "T-2", "T-4"]


async def test_containing_matches_every_word_anywhere_in_the_text_case_folded(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "The Mouser order arrived"))
    await log.append(turn("T-2", "C-1", 1_001.0, "Mouser sent a quote"))
    await log.append(turn("T-3", "C-1", 1_002.0, "The order is late", speaker="assistant"))
    await log.append(turn("T-4", "C-1", 1_003.0, "mouser order, secret", off_record=True))
    found = await log.containing(["MOUSER", "order"], 0.0, 2_000.0, 10)
    assert [t.turn_id for t in found] == ["T-1"]
    assert [t.turn_id for t in await log.containing(["order"], 0.0, 2_000.0, 10)] == [
        "T-3",
        "T-1",
    ]


async def test_containing_returns_the_newest_matches_up_to_the_limit(log: TurnLog):
    for i in range(4):
        await log.append(turn(f"T-{i}", "C-1", 1_000.0 + i, f"invoice {i}"))
    assert [t.turn_id for t in await log.containing(["invoice"], 0.0, 2_000.0, 2)] == [
        "T-3",
        "T-2",
    ]


async def test_containing_folds_greek_and_cyrillic_case(log: TurnLog):
    await log.append(turn("T-1", "C-1", 1_000.0, "Πάμε στην ΑΘΉΝΑ αύριο"))
    await log.append(turn("T-2", "C-1", 1_001.0, "Привет, как дела"))
    assert [t.turn_id for t in await log.containing(["αθήνα"], 0.0, 2_000.0, 10)] == ["T-1"]
    assert [t.turn_id for t in await log.containing(["ПРИВЕТ"], 0.0, 2_000.0, 10)] == ["T-2"]
    assert await log.count_containing(["привет", "дела"], 0.0, 2_000.0) == 1
