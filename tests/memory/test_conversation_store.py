from jarvis.contracts import ConversationRecord
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.turn_log import TurnLog
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import turn


async def test_pending_lists_ended_unmarked_conversations_oldest_first(database: Database):
    store = ConversationStore(database)
    starts = {"C-3": 3_000.0, "C-1": 1_000.0, "C-2": 2_000.0, "C-empty": 500.0, "C-open": 100.0}
    for conversation_id, started_ts in starts.items():
        await store.open(conversation_id, started_ts)
    await store.close("C-3", 3_500.0, 4)
    await store.close("C-1", 1_500.0, 6)
    await store.close("C-2", 2_500.0, 2)
    await store.close("C-empty", 9_500.0, 0)
    await store.mark_ingested("C-2")
    await store.mark_captured("C-1")
    assert [c.conversation_id for c in await store.pending_ingest()] == ["C-1", "C-3"]
    assert [c.conversation_id for c in await store.pending_capture()] == ["C-2", "C-3"]


async def test_close_orphans_ends_open_conversations_at_their_last_turn(
    database: Database, embedder: FakeEmbedder
):
    store = ConversationStore(database)
    turns = TurnLog(database, embedder)
    await store.open("C-closed", 100.0)
    await store.open("C-turns", 1_000.0)
    await store.open("C-empty", 2_000.0)
    await turns.append(turn("T-1", "C-closed", 110.0, "hi"))
    await store.close("C-closed", 120.0, 1)
    await turns.append(turn("T-2", "C-turns", 1_010.0, "hello"))
    await turns.append(turn("T-3", "C-turns", 1_020.0, "how are you"))
    assert await store.close_orphans(9_000.0) == ["C-turns", "C-empty"]
    rows = await database.run(
        lambda connection: connection.execute(
            "SELECT conversation_id, ended_ts, n_turns FROM conversations ORDER BY started_ts"
        ).fetchall()
    )
    assert [tuple(row) for row in rows] == [
        ("C-closed", 120.0, 1),
        ("C-turns", 1_021.0, 2),
        ("C-empty", 9_000.0, 0),
    ]
    assert [c.conversation_id for c in await store.pending_ingest()] == ["C-closed", "C-turns"]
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


async def test_since_returns_conversations_started_after(conversations):
    assert [c.conversation_id for c in await conversations.since(1_500.0)] == ["C-2"]
    assert [c.conversation_id for c in await conversations.since(2_000.0)] == ["C-2"]
    assert [c.conversation_id for c in await conversations.since(500.0)] == ["C-1", "C-2"]


async def test_lifecycle_and_previous(database: Database):
    store = ConversationStore(database)
    await store.open("C-1", 1_000.0)
    assert await store.previous() is None
    await store.close("C-1", 1_500.0, 12)
    await store.open("C-2", 2_000.0)
    await store.mark_ingested("C-1")
    await store.mark_captured("C-1")
    previous = await store.previous()
    assert previous.model_dump(exclude={"ingested_ts", "captured_ts"}) == ConversationRecord(
        conversation_id="C-1",
        started_ts=1_000.0,
        ended_ts=1_500.0,
        n_turns=12,
        ingested_ts=None,
        captured_ts=None,
    ).model_dump(exclude={"ingested_ts", "captured_ts"})
    assert previous.ingested_ts is not None
    assert previous.captured_ts is not None
