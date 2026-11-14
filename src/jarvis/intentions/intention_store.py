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
                "INSERT INTO intentions (intention_id, kind, text, trigger, due_ts, cue, status, "
                "created_ts, done_ts, turn_id, task_id) VALUES (:intention_id, :kind, :text, "
                ":trigger, :due_ts, :cue, :status, :created_ts, :done_ts, :turn_id, :task_id)",
                intention.model_dump(),
            )
        )

    async def open(self) -> list[Intention]:
        """Returns the open intentions, oldest first."""
        return await self._select("status = 'open' ORDER BY created_ts")

    async def due(self, now: float) -> list[Intention]:
        """Returns the open clock intentions due at or before `now`, earliest first."""
        return await self._select(
            "status = 'open' AND trigger IN ('clock', 'both') AND due_ts <= ? ORDER BY due_ts",
            (now,),
        )

    async def night(self) -> list[Intention]:
        """Returns the open night questions, oldest first."""
        return await self._select("status = 'open' AND trigger = 'night' ORDER BY created_ts")

    async def curiosity(self) -> list[Intention]:
        """Returns the open curiosity intentions, newest first."""
        return await self._select("status = 'open' AND kind = 'curiosity' ORDER BY created_ts DESC")

    async def curiosity_closed_since(self, ts: float) -> list[Intention]:
        """Returns the curiosity intentions closed at or after `ts`, latest closed first."""
        return await self._select(
            "status != 'open' AND kind = 'curiosity' AND done_ts >= ? ORDER BY done_ts DESC",
            (ts,),
        )

    async def attach_task(self, intention_id: str, task_id: str, now: float) -> bool:
        """Closes the open night question as done with the task that answers it.

        Returns whether an open row changed.
        """
        cursor = await self._database.run(
            lambda connection: connection.execute(
                "UPDATE intentions SET status = 'done', done_ts = ?, task_id = ? "
                "WHERE intention_id = ? AND status = 'open' AND trigger = 'night'",
                (now, task_id, intention_id),
            )
        )
        return cursor.rowcount > 0

    async def due_between(self, start: float, end: float) -> list[Intention]:
        """Returns the open clock intentions due from `start` up to `end`, by due time."""
        return await self._select(
            "status = 'open' AND trigger IN ('clock', 'both') AND due_ts >= ? AND due_ts <= ? "
            "ORDER BY due_ts",
            (start, end),
        )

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
