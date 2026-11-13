import time

from loguru import logger

from jarvis.contracts import ConversationRecord
from jarvis.sleep.maintenance_jobs import MaintenanceJobs
from tests.contracts.samples import CONVERSATION_RECORD


class Retention:
    """Records the time of each `run`."""

    def __init__(self):
        self.runs: list[float] = []

    async def run(self, now: float) -> list[str]:
        """Records `now`."""
        self.runs.append(now)
        return []


def conversation(conversation_id: str) -> ConversationRecord:
    return CONVERSATION_RECORD.model_copy(update={"conversation_id": conversation_id})


def job(name: str, calls: list[str], fail: bool = False):
    """Returns a job that records `name` and its conversation, failing when `fail` is set."""

    async def run(conversation_id: str | None = None):
        calls.append(name if conversation_id is None else f"{name} {conversation_id}")
        if fail:
            raise RuntimeError(name)

    run.__qualname__ = name
    return run


async def test_drain_end_runs_each_job_over_each_pending_conversation():
    records = [conversation("C-1"), conversation("C-2")]
    calls: list[str] = []

    async def pending():
        return records

    jobs = MaintenanceJobs(
        end=[(pending, job("ingest", calls))],
        light=[], long=[], daily=[], weekly=[], retention=Retention(),
    )
    await jobs.drain_end()
    assert calls == ["ingest C-1", "ingest C-2"]


async def test_a_failing_job_is_logged_and_the_drain_continues():
    records = [conversation("C-1")]
    calls: list[str] = []
    logs = []
    sink = logger.add(logs.append, level="ERROR", format="{message}")

    async def pending():
        return records

    jobs = MaintenanceJobs(
        end=[(pending, job("ingest", calls, fail=True)), (pending, job("capture", calls))],
        light=[], long=[], daily=[], weekly=[], retention=Retention(),
    )
    try:
        await jobs.drain_end()
    finally:
        logger.remove(sink)
    assert calls == ["ingest C-1", "capture C-1"]
    assert any("ingest over C-1 failed" in log for log in logs)


async def test_retire_guests_runs_retention_at_the_current_time():
    retention = Retention()
    jobs = MaintenanceJobs(
        end=[], light=[], long=[], daily=[], weekly=[], retention=retention
    )
    await jobs.retire_guests()
    assert len(retention.runs) == 1
    assert abs(retention.runs[0] - time.time()) < 5.0
