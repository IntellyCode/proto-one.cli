import numpy as np

from jarvis.contracts import Place
from jarvis.memory.database import Database
from jarvis.places.place_store import PlaceStore

VECTOR = np.array([0.6, 0.8], dtype=np.float32)


async def test_put_then_all_returns_the_place_and_its_vector(database: Database):
    store = PlaceStore(database)
    await store.put("/papers", "the papers folder", VECTOR, 100.0)
    [(place, vector)] = await store.all()
    assert place == Place(
        path="/papers",
        what="the papers folder",
        last_used_ts=100.0,
        uses=1,
        created_ts=100.0,
    )
    np.testing.assert_array_equal(vector, VECTOR)


async def test_put_again_adds_a_use_and_clears_stale(database: Database):
    store = PlaceStore(database)
    await store.put("/papers", "the papers folder", VECTOR, 100.0)
    await store.stale("/papers", 200.0)
    await store.put("/papers", "the papers", np.array([1.0, 0.0], dtype=np.float32), 300.0)
    [(place, vector)] = await store.all()
    assert place.what == "the papers"
    assert place.uses == 2
    assert place.last_used_ts == 300.0
    assert place.created_ts == 100.0
    assert place.stale_ts is None
    np.testing.assert_array_equal(vector, np.array([1.0, 0.0], dtype=np.float32))


async def test_used_clears_stale(database: Database):
    store = PlaceStore(database)
    await store.put("/papers", "the papers folder", VECTOR, 100.0)
    await store.stale("/papers", 2.0)
    await store.used(["/papers"], 3.0)
    [(place, _)] = await store.all()
    assert place.stale_ts is None
    assert place.uses == 2
    assert place.last_used_ts == 3.0


async def test_present_clears_stale_and_keeps_uses(database: Database):
    store = PlaceStore(database)
    await store.put("/papers", "the papers folder", VECTOR, 100.0)
    await store.stale("/papers", 2.0)
    await store.present(["/papers"])
    [(place, _)] = await store.all()
    assert place.stale_ts is None
    assert place.uses == 1


async def test_stale_keeps_its_first_time(database: Database):
    store = PlaceStore(database)
    await store.put("/papers", "the papers folder", VECTOR, 100.0)
    await store.stale("/papers", 2.0)
    await store.stale("/papers", 5.0)
    [(place, _)] = await store.all()
    assert place.stale_ts == 2.0


async def test_count(database: Database):
    store = PlaceStore(database)
    assert await store.count() == 0
    await store.put("/papers", "the papers folder", VECTOR, 100.0)
    await store.put("/notes", "notes", VECTOR, 200.0)
    assert await store.count() == 2
