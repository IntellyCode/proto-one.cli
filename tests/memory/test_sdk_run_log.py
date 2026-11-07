from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from jarvis.memory.database import Database
from jarvis.memory.sdk_run_log import SdkRunLog
from tests.contracts.samples import SDK_RUN_RECORD


@pytest.mark.parametrize("timezone", [None, "Pacific/Kiritimati"])
async def test_spent_today_sums_only_the_current_local_day(database: Database, timezone):
    log = SdkRunLog(database, timezone)
    zone = None if timezone is None else ZoneInfo(timezone)
    midnight = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    runs = [
        ("S-1", "heartbeat", midnight - 1.0, 5.0),
        ("S-2", "heartbeat", midnight + 1.0, 0.25),
        ("S-3", "heartbeat", midnight + 2.0, None),
        ("S-4", "heartbeat", midnight + 3.0, 0.5),
        ("S-5", "worker", midnight + 4.0, 2.0),
    ]
    for run_id, role, started_ts, cost_usd in runs:
        await log.record(
            SDK_RUN_RECORD.model_copy(
                update={
                    "run_id": run_id,
                    "role": role,
                    "started_ts": started_ts,
                    "cost_usd": cost_usd,
                }
            )
        )
    assert await log.spent_today("heartbeat") == pytest.approx(0.75)
    assert await log.spent_today("lessons") == 0.0
