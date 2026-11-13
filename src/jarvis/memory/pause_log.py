import json

from jarvis.contracts import EotMode, PauseRecord
from jarvis.memory.database import Database


class PauseLog:
    """The `pauses` table: each user pause with the fusion ticks that decided it."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def append(self, record: PauseRecord) -> None:
        """Stores `record`."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO pauses (pause_id, conversation_id, turn_id, started_ts, ended_ts, "
                "verdict, end_of_turn_mode, ticks, outcome, mode, rule_version, audio_path, "
                "censored) VALUES (:pause_id, :conversation_id, :turn_id, :started_ts, :ended_ts, "
                ":verdict, :end_of_turn_mode, :ticks, :outcome, :mode, :rule_version, "
                ":audio_path, :censored)",
                {**record.model_dump(), "ticks": json.dumps(record.ticks)},
            )
        )

    async def mark_resumed(self, pause_id: str) -> None:
        """Sets the outcome of a committed pause to `committed_then_resumed`."""
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE pauses SET outcome = 'committed_then_resumed' WHERE pause_id = ?",
                (pause_id,),
            )
        )

    async def all(self, mode: EotMode | None = None) -> list[PauseRecord]:
        """Returns every pause, of `mode` when set, in start order."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM pauses WHERE (:mode IS NULL OR mode = :mode) ORDER BY started_ts",
                {"mode": mode},
            ).fetchall()
        )
        return [
            PauseRecord.model_validate({**row, "ticks": json.loads(row["ticks"])}) for row in rows
        ]
