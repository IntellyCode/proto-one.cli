from jarvis.contracts import ConversationRecord
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.turn_log import TurnLog
from tests.memory.samples import turn


async def test_close_orphans_ends_open_conversations_at_their_last_turn(
    database: Database,
):
    store = ConversationStore(database)
    turns = TurnLog(database)
    await store.open("C-closed", 100.0)
    await store.open("C-turns", 1_000.0)
    await store.open("C-empty", 2_000.0)
    await turns.append(turn("T-1", "C-closed", 110.0, "hi"))
    await store.close("C-closed", 120.0)
    await turns.append(turn("T-2", "C-turns", 1_010.0, "hello"))
    await turns.append(turn("T-3", "C-turns", 1_020.0, "how are you"))
    assert await store.close_orphans(9_000.0) == ["C-turns", "C-empty"]
    rows = await database.run(
        lambda connection: connection.execute(
            "SELECT conversation_id, ended_ts FROM conversations ORDER BY started_ts"
        ).fetchall()
    )
    assert [tuple(row) for row in rows] == [
        ("C-closed", 120.0),
        ("C-turns", 1_021.0),
        ("C-empty", 9_000.0),
    ]
    assert await store.close_orphans(9_500.0) == []


async def test_close_orphans_leaves_the_kept_conversation_open(database: Database):
    store = ConversationStore(database)
    await store.open("C-kept", 1_000.0)
    await store.open("C-other", 2_000.0)
    assert await store.close_orphans(9_000.0, keep="C-kept") == ["C-other"]
    rows = await database.run(
        lambda connection: connection.execute(
            "SELECT conversation_id, ended_ts FROM conversations ORDER BY started_ts"
        ).fetchall()
    )
    assert [(row["conversation_id"], row["ended_ts"]) for row in rows] == [
        ("C-kept", None),
        ("C-other", 9_000.0),
    ]


async def test_lifecycle_and_previous(database: Database):
    store = ConversationStore(database)
    await store.open("C-1", 1_000.0)
    assert await store.previous() is None
    await store.close("C-1", 1_500.0)
    await store.open("C-2", 2_000.0)
    assert await store.previous() == ConversationRecord(
        conversation_id="C-1", started_ts=1_000.0, ended_ts=1_500.0
    )
