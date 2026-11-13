from jarvis.contracts import Briefing
from jarvis.memory.database import Database
from jarvis.night.briefing_store import BriefingStore


async def test_put_get_latest(database: Database):
    store = BriefingStore(database)
    first = Briefing(day="2026-11-13", text="first night", created_ts=1.0)
    second = Briefing(day="2026-11-14", text="second night", created_ts=2.0)
    await store.put(first)
    await store.put(second)
    assert await store.get("2026-11-13") == first
    assert await store.get("2026-11-15") is None
    assert await store.latest() == second


async def test_offer_once(database: Database):
    store = BriefingStore(database)
    await store.put(Briefing(day="2026-11-13", text="the facts", created_ts=1.0))
    assert await store.offer("2026-11-13", 5.0) is True
    assert await store.offer("2026-11-13", 6.0) is False
    assert (await store.get("2026-11-13")).offered_ts == 5.0
    assert await store.offer("2026-11-14", 5.0) is False
