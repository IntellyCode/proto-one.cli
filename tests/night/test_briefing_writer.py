from datetime import UTC, datetime

from jarvis.contracts import HeartbeatRecord, Intention, WorkerTaskRecord
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.database import Database
from jarvis.memory.task_store import TaskStore
from jarvis.night.briefing_store import BriefingStore
from jarvis.night.briefing_writer import BriefingWriter

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=UTC).timestamp()
DUE = datetime(2026, 11, 13, 9, 30, tzinfo=UTC).timestamp()
DAY = "2026-11-13"


class FixedTime:
    """Renders timestamps in UTC."""

    def local(self, ts: float) -> datetime:
        """Returns `ts` in UTC."""
        return datetime.fromtimestamp(ts, UTC)


class FakeHeartbeats:
    """Returns the stored ticks at or after the time asked for."""

    def __init__(self, records: list[HeartbeatRecord]) -> None:
        self.records = records
        self.since_ts: float | None = None

    async def since(self, ts: float) -> list[HeartbeatRecord]:
        """Returns the records at or after `ts` and keeps the bound."""
        self.since_ts = ts
        return [record for record in self.records if record.ts >= ts]


def tick(tick_id: str, ts: float, outcome: str, page: str, summary: str) -> HeartbeatRecord:
    return HeartbeatRecord(
        tick_id=tick_id,
        tick_type="wiki_read",
        ts=ts,
        page=page,
        outcome=outcome,
        summary=summary,
        question=None,
        importance=None,
        proposal_id=None,
        cost_usd=None,
    )


def task(
    task_id: str,
    said: str,
    status: str = "done",
    speech: str | None = None,
    error: str | None = None,
) -> WorkerTaskRecord:
    return WorkerTaskRecord(
        task_id=task_id,
        conversation_id=None,
        origin_turn_id=None,
        question="q",
        kind="research",
        effort="medium",
        created_ts=1.0,
        started_by="quick",
        said=said,
        done_when="",
        cwd=None,
        writes=[],
        deliver="on_ask",
        session_id="S-1",
        status=status,
        started_ts=None,
        finished_ts=None,
        speech=speech,
        detail=None,
        sources=[],
        cost_usd=None,
        error=error,
        injected_ids=[],
    )


def writer(database: Database, heartbeats: FakeHeartbeats) -> BriefingWriter:
    return BriefingWriter(
        BriefingStore(database), heartbeats, TaskStore(database), IntentionStore(database),
        FixedTime(),
    )


async def test_findings_results_and_due_items_in_order(database: Database):
    heartbeats = FakeHeartbeats(
        [
            tick("H-1", NOW - 3_600, "finding", "wiki/leases.md", "the lease runs to March"),
            tick("H-2", NOW - 1_800, "quiet", "wiki/rates.md", "nothing new"),
        ]
    )
    tasks = TaskStore(database)
    await tasks.upsert(
        task("K-1", "is the lease fair?", speech="The break clause is short; read it twice.")
    )
    await IntentionStore(database).add(
        Intention(
            intention_id="I-1",
            text="call Alex about the lease",
            trigger="clock",
            due_ts=DUE,
            cue=None,
            status="open",
            created_ts=1.0,
        )
    )
    briefing = await writer(database, heartbeats).write(DAY, ["K-1"], NOW)
    assert briefing.text == (
        f"Briefing for {DAY}.\n"
        "Read wiki/leases.md: the lease runs to March\n"
        "1 more pages read with nothing new.\n"
        'Thought over "is the lease fair?": The break clause is short; read it twice. '
        "(task K-1)\n"
        "Due today at 09:30: call Alex about the lease"
    )
    assert heartbeats.since_ts == NOW - 86_400


async def test_a_quiet_night_says_so(database: Database):
    briefing = await writer(database, FakeHeartbeats([])).write(DAY, [], NOW)
    assert briefing.text == f"Briefing for {DAY}: a quiet night with nothing new."


async def test_a_failed_question_says_it_failed(database: Database):
    await TaskStore(database).upsert(
        task("K-1", "is the lease fair?", status="failed", error="usage paused")
    )
    briefing = await writer(database, FakeHeartbeats([])).write(DAY, ["K-1"], NOW)
    assert briefing.text == (
        f"Briefing for {DAY}.\n"
        'Thought over "is the lease fair?": it failed: usage paused'
    )


async def test_heartbeat_summaries_and_worker_speech_are_whole(database: Database):
    summary = "the lease runs to March and the break clause names a survey, " * 8 + "and a fee"
    speech = "the term is short and the break clause is unusual, " * 8 + "so read it twice"
    heartbeats = FakeHeartbeats(
        [tick("H-1", NOW - 60, "finding", "wiki/leases.md", summary)]
    )
    await TaskStore(database).upsert(task("K-1", "is the lease fair?", speech=speech))
    briefing = await writer(database, heartbeats).write(DAY, ["K-1"], NOW)
    assert summary in briefing.text
    assert speech in briefing.text
