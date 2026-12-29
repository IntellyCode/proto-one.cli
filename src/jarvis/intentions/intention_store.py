from jarvis.contracts import Intention, IntentionStatus
from jarvis.memory.database import Database


class IntentionStore:
    """The `intentions` table: what Jarvis holds to do or say later."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def add(self, intention: Intention) -> None:
        """Stores `intention`."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO intentions (intention_id, text, due_ts, status, created_ts, done_ts) "
                "VALUES (:intention_id, :text, :due_ts, :status, :created_ts, :done_ts)",
                intention.model_dump(),
            )
        )

    async def open(self) -> list[Intention]:
        """Returns the open intentions, oldest first."""
        return await self._select("status = 'open' ORDER BY created_ts")

    async def due(self, now: float) -> list[Intention]:
        """Returns the open intentions due at or before `now`, earliest first."""
        return await self._select("status = 'open' AND due_ts <= ? ORDER BY due_ts", (now,))

    async def close(self, intention_id: str, status: IntentionStatus, now: float) -> bool:
        """Sets `status` and `now` on the open intention `intention_id`.

        Returns whether an open row changed.
        """
        cursor = await self._database.run(
            lambda connection: connection.execute(
                "UPDATE intentions SET status = ?, done_ts = ? WHERE intention_id = ? "
                "AND status = 'open'",
                (status, now, intention_id),
            )
        )
        return cursor.rowcount > 0

    async def _select(self, where: str, parameters: tuple = ()) -> list[Intention]:
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT * FROM intentions WHERE {where}", parameters
            ).fetchall()
        )
        return [Intention.model_validate({**row}) for row in rows]
