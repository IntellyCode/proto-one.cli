import sqlite3

import pytest

from jarvis.contracts import Thought
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.thought_repository import StoredThought, ThoughtStore
from tests.memory.samples import corrupt


def thought(thought_id: str, conversation_id: str, created_ts: float, **fields) -> Thought:
    return Thought(
        **{
            "thought_id": thought_id,
            "conversation_id": conversation_id,
            "level": "second",
            "text": "The paper is from 2019.",
            "grounds": "The wiki page dates it 2019.",
            "as_of_turn_id": "T-4",
            "fate": "queued",
            "created_ts": created_ts,
            **fields,
        }
    )


@pytest.fixture
def thoughts(database: Database, conversations: ConversationStore) -> ThoughtStore:
    return ThoughtStore(database)


async def test_an_added_thought_reads_back_unlabelled(thoughts: ThoughtStore):
    await thoughts.add(thought("R-1", "C-1", 10.0, level="background", grounds=None))
    [stored] = await thoughts.for_conversation("C-1")
    assert stored == StoredThought(
        **thought("R-1", "C-1", 10.0, level="background", grounds=None).model_dump(),
        fate_ts=None,
        voiced_turn_id=None,
        outcome=None,
        target=None,
    )


async def test_a_fate_update_stores_its_time_and_voiced_turn(thoughts: ThoughtStore):
    await thoughts.add(thought("R-1", "C-1", 10.0))
    await thoughts.set_fate("R-1", "voiced", 12.5, "T-5")
    [stored] = await thoughts.for_conversation("C-1")
    assert (stored.fate, stored.fate_ts, stored.voiced_turn_id) == ("voiced", 12.5, "T-5")


async def test_labels_store_the_outcome_and_target(thoughts: ThoughtStore):
    await thoughts.add(thought("R-1", "C-1", 10.0))
    await thoughts.set_fate("R-1", "voiced", 12.5, "T-5")
    await thoughts.set_outcome("R-1", "waved_off", "relevance")
    [stored] = await thoughts.for_conversation("C-1")
    assert (stored.fate, stored.outcome, stored.target) == ("voiced", "waved_off", "relevance")


async def test_a_conversation_reads_its_own_thoughts_oldest_first(thoughts: ThoughtStore):
    await thoughts.add(thought("R-2", "C-1", 20.0))
    await thoughts.add(thought("R-1", "C-1", 10.0))
    await thoughts.add(thought("R-3", "C-2", 15.0))
    assert [t.thought_id for t in await thoughts.for_conversation("C-1")] == ["R-1", "R-2"]


async def test_recent_returns_the_newest_thoughts_of_every_conversation(thoughts: ThoughtStore):
    await thoughts.add(thought("R-1", "C-1", 10.0))
    await thoughts.add(thought("R-2", "C-2", 30.0))
    await thoughts.add(thought("R-3", "C-1", 20.0))
    assert [t.thought_id for t in await thoughts.recent(2)] == ["R-2", "R-3"]


async def test_a_thought_of_an_unopened_conversation_raises(thoughts: ThoughtStore):
    with pytest.raises(sqlite3.IntegrityError):
        await thoughts.add(thought("R-1", "C-9", 10.0))


async def test_a_label_outside_the_vocabulary_raises(thoughts: ThoughtStore):
    await thoughts.add(thought("R-1", "C-1", 10.0))
    with pytest.raises(sqlite3.IntegrityError):
        await thoughts.set_outcome("R-1", "loved", "content")  # type: ignore[arg-type]


async def test_a_lost_write_raises(database: Database, thoughts: ThoughtStore):
    await corrupt(database, "thoughts", "INSERT", "text = 'changed'")
    with pytest.raises(LostWriteError, match="thoughts"):
        await thoughts.add(thought("R-1", "C-1", 10.0))
