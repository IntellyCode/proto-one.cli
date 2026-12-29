from jarvis.contracts import SdkRunRecord
from jarvis.memory.database import Database


class SdkRunLog:
    """The `sdk_runs` table; implements `RunSink` for the SDK gateway."""

    def __init__(self, database: Database) -> None:
        self._database = database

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
