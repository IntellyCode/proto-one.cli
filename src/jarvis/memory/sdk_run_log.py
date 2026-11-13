from datetime import datetime
from zoneinfo import ZoneInfo

from jarvis.contracts import Role, SdkRunRecord
from jarvis.memory.database import Database


class SdkRunLog:
    """The `sdk_runs` table; implements `RunSink` for the SDK gateway.

    The day of `spent_today` is the calendar day in `timezone`, or in the system local zone when
    `timezone` is None.
    """

    def __init__(self, database: Database, timezone: str | None) -> None:
        self._database = database
        self._zone = None if timezone is None else ZoneInfo(timezone)

    async def record(self, run: SdkRunRecord) -> None:
        """Stores one finished SDK run."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO sdk_runs (run_id, role, model, effort, job_id, started_ts, "
                "finished_ts, num_turns, cost_usd, stop_reason, is_error) VALUES (:run_id, :role, "
                ":model, :effort, :job_id, :started_ts, :finished_ts, :num_turns, :cost_usd, "
                ":stop_reason, :is_error)",
                run.model_dump(),
            )
        )

    async def spent_today(self, role: Role) -> float:
        """Returns the summed cost in USD of the runs of `role` started since local midnight."""
        midnight = datetime.now(self._zone).replace(hour=0, minute=0, second=0, microsecond=0)
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT COALESCE(SUM(cost_usd), 0.0) AS spent FROM sdk_runs "
                "WHERE role = ? AND started_ts >= ?",
                (role, midnight.timestamp()),
            ).fetchone()
        )
        return row["spent"]
