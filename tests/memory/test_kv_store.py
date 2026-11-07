from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore


async def test_set_replaces_and_get_returns_the_latest_value(database: Database):
    kv = KvStore(database)
    assert await kv.get("last_sleep_ts") is None
    await kv.set("last_sleep_ts", "1")
    await kv.set("last_sleep_ts", "2")
    assert await kv.get("last_sleep_ts") == "2"
