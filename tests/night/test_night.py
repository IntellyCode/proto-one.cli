from datetime import UTC, datetime

from jarvis.contracts import Briefing
from jarvis.heartbeat.quiet_hours import QuietHours
from jarvis.memory.database import Database
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.task_store import TaskStore
from jarvis.night import Night
from jarvis.night.briefing_store import BriefingStore

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=UTC).timestamp()
DAY = "2026-11-13"


class FixedTime:
    """Renders timestamps in UTC."""

    def local(self, ts: float) -> datetime:
        """Returns `ts` in UTC."""
        return datetime.fromtimestamp(ts, UTC)


async def submit(request):
    raise AssertionError("no task starts here")


def make_night(database: Database) -> Night:
    return Night(
        database,
        TaskStore(database),
        HeartbeatLog(database),
        submit,
        QuietHours("22:00", "06:00"),
        FixedTime(),
        lambda: ("C-1", None),
        clock=lambda: NOW,
    )


async def test_ready_offers_an_unread_briefing_once(database: Database):
    await BriefingStore(database).put(
        Briefing(day=DAY, text="the night's facts", created_ts=NOW - 60)
    )
    night = make_night(database)
    assert await night.ready(NOW) == f"the briefing for {DAY} is ready and unheard"
    assert await night.ready(NOW) is None
    assert (await BriefingStore(database).get(DAY)).offered_ts == NOW
