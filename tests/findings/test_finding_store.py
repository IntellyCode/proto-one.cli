import numpy as np

from jarvis.contracts import WaitingFinding
from jarvis.findings.finding_store import FindingStore
from jarvis.memory.database import Database

VECTOR = np.array([0.6, 0.8], dtype=np.float32)


def finding(finding_id: str = "W-1", created_ts: float = 100.0, expires_ts: float = 200.0):
    return WaitingFinding(
        finding_id=finding_id,
        source="heartbeat",
        source_ref="H-1",
        text="The page links two puzzles.",
        created_ts=created_ts,
        expires_ts=expires_ts,
    )


async def test_add_then_open_returns_the_vector(database: Database):
    store = FindingStore(database)
    await store.add(finding(), VECTOR)
    [(stored, vector)] = await store.open(150.0)
    assert stored == finding()
    np.testing.assert_array_equal(vector, VECTOR)


async def test_open_leaves_out_expired_and_surfaced(database: Database):
    store = FindingStore(database)
    await store.add(finding("W-1"), VECTOR)
    await store.add(finding("W-2", created_ts=120.0), VECTOR)
    await store.add(finding("W-3", created_ts=130.0, expires_ts=140.0), VECTOR)
    await store.surface(["W-2"], 150.0, "C-1")
    [(stored, _)] = await store.open(150.0)
    assert stored.finding_id == "W-1"
