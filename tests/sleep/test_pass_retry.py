import time
from types import SimpleNamespace

import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import MaintenanceFinished
from jarvis.memory import MemoryStore
from jarvis.sleep.maintenance_jobs import MaintenanceJobs
from jarvis.sleep.pass_retry import PassRetry
from tests.memory.samples import turn
from tests.sleep.samples import seed


async def failing_ingest(conversation_id: str):
    raise KeyError("PN-gone")


def drain(retry: PassRetry, store: MemoryStore) -> MaintenanceJobs:
    return MaintenanceJobs(
        end=[(store.conversations.pending_ingest, retry.guard(failing_ingest))],
        light=[], long=[], daily=[], weekly=[],
    )


async def test_failures_back_off_doubling_then_park_with_one_report(
    store: MemoryStore, config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    await seed(store, [turn("T-1", "C-1", 1_000.0, "Hello.", speaker="user")])
    events: list[MaintenanceFinished] = []
    retry = PassRetry(
        store.conversations, SimpleNamespace(publish=events.append), config.sleep, "ingest",
        "sleep_agent",
    )
    jobs = drain(retry, store)
    errors: list[str] = []
    sink = logger.add(errors.append, level="ERROR", format="{message}")
    now = time.time()
    delays = []
    try:
        for attempt in range(config.sleep.ingest_max_attempts):
            at = now + 10_000.0 * attempt
            monkeypatch.setattr(time, "time", lambda at=at: at)
            await jobs.drain_end()
            [row] = await store.database.run(
                lambda connection: connection.execute(
                    "SELECT ingest_retry_ts FROM conversations"
                ).fetchall()
            )
            delays.append(round(row[0] - at))
    finally:
        logger.remove(sink)
    backoff = config.sleep.ingest_backoff_s
    assert delays[:3] == [backoff, 2 * backoff, 4 * backoff]
    assert await store.conversations.pending_ingest() == []
    summary = "Ingest of C-1 parked after 4 failures: KeyError: 'PN-gone'"
    assert [(event.role, event.job_id, event.summary) for event in events] == [
        ("sleep_agent", "C-1", summary)
    ]
    assert f"{summary}\n" in errors
