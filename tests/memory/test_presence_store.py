from jarvis.contracts import PresenceRollup, PresenceTransition
from jarvis.memory.database import Database
from jarvis.memory.presence_store import PresenceStore


def rollup(window_start: float, present_fraction: float) -> PresenceRollup:
    return PresenceRollup(
        ts=window_start,
        window_start=window_start,
        present_fraction=present_fraction,
        dominant_activity="typing",
        mean_valence=0.1,
        mean_arousal=None,
        n_frames_with_face=40,
    )


async def test_latest_rollup_returns_the_latest_window(database: Database):
    store = PresenceStore(database)
    assert await store.latest_rollup() is None
    await store.append_rollup(rollup(60.0, 0.5))
    await store.append_rollup(rollup(120.0, 0.25))
    await store.append_rollup(rollup(120.0, 1.0))
    assert await store.latest_rollup() == rollup(120.0, 1.0)


async def test_rollups_returns_the_window_in_time_order(database: Database):
    store = PresenceStore(database)
    for window_start in (180.0, 0.0, 120.0, 60.0, 240.0):
        await store.append_rollup(rollup(window_start, 0.5))
    assert await store.rollups(60.0, 180.0) == [
        rollup(60.0, 0.5),
        rollup(120.0, 0.5),
        rollup(180.0, 0.5),
    ]
    assert await store.rollups(300.0, 400.0) == []


async def test_append_transition(database: Database):
    store = PresenceStore(database)
    event = PresenceTransition(
        ts=5.0, present=True, identity="owner", attention="screen", activity="typing", conf=0.9
    )
    await store.append_transition(event)
    row = await database.run(
        lambda connection: connection.execute("SELECT * FROM presence_log").fetchone()
    )
    assert tuple(row) == (5.0, 1, "owner", "screen", "typing", 0.9)
