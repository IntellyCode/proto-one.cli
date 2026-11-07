from types import SimpleNamespace

from jarvis.app.appraisal_queue import AppraisalQueue
from jarvis.contracts import ConversationRecord


def record(conversation_id: str, started_ts: float) -> ConversationRecord:
    return ConversationRecord(
        conversation_id=conversation_id,
        started_ts=started_ts,
        ended_ts=started_ts + 60.0,
        n_turns=2,
        ingested_ts=None,
        captured_ts=None,
    )


async def test_returns_each_watched_conversation_once_after_ingest_and_capture():
    store = SimpleNamespace(ingest=[record("C-2", 2.0), record("C-1", 1.0)], capture=[])

    async def pending_ingest() -> list[ConversationRecord]:
        return store.ingest

    async def pending_capture() -> list[ConversationRecord]:
        return store.capture

    queue = AppraisalQueue(
        SimpleNamespace(pending_ingest=pending_ingest, pending_capture=pending_capture)
    )
    watched = queue.watch(pending_ingest)
    assert [r.conversation_id for r in await watched()] == ["C-2", "C-1"]
    assert await queue.pending() == []
    store.ingest = [record("C-2", 2.0)]
    store.capture = [record("C-2", 2.0)]
    assert [r.conversation_id for r in await queue.pending()] == ["C-1"]
    store.ingest = []
    assert [r.conversation_id for r in await queue.pending()] == []
    store.capture = []
    assert [r.conversation_id for r in await queue.pending()] == ["C-2"]
    assert await queue.pending() == []
