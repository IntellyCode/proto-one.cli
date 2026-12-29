from jarvis.contracts import Notice
from jarvis.memory.database import Database
from jarvis.memory.notice_store import NoticeStore


def notice(key: str, ts: float = 10.0, text: str = "[Status]: news.", **fields) -> Notice:
    return Notice(ts=ts, key=key, kind="status", text=text, **fields)


async def test_waiting_notices_come_back_oldest_first_with_their_expiry(database: Database):
    store = NoticeStore(database)
    await store.post(notice("b", 20.0, expires_ts=30.0))
    await store.post(notice("a", 10.0))
    assert await store.waiting() == [notice("a", 10.0), notice("b", 20.0, expires_ts=30.0)]


async def test_a_waiting_key_takes_the_new_text(database: Database):
    store = NoticeStore(database)
    await store.post(notice("a"))
    assert await store.post(notice("a", 50.0, "[Status]: newer."))
    assert await store.waiting() == [notice("a", 10.0, "[Status]: newer.")]


async def test_a_told_key_stays_told(database: Database):
    store = NoticeStore(database)
    await store.post(notice("a"))
    await store.told(["a"])
    assert not await store.post(notice("a"))
    assert await store.waiting() == []
    assert await store.told_keys(["a", "b"]) == {"a"}
