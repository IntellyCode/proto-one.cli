from jarvis.contracts import PresenceRollup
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
