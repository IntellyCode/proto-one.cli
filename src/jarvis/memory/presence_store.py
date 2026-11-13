from jarvis.contracts import PresenceRollup, PresenceTransition
from jarvis.memory.database import Database


class PresenceStore:
    """The `presence_log` and `presence_rollup` tables."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def append_transition(self, event: PresenceTransition) -> None:
        """Stores one presence transition."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO presence_log (ts, present, identity, attention, activity, conf) "
                "VALUES (:ts, :present, :identity, :attention, :activity, :conf)",
                event.model_dump(),
            )
        )

    async def append_rollup(self, event: PresenceRollup) -> None:
        """Stores one rollup, replacing an earlier rollup of the same window."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT OR REPLACE INTO presence_rollup (window_start, present_fraction, "
                "dominant_activity, mean_valence, mean_arousal, n_frames_with_face) VALUES "
                "(:window_start, :present_fraction, :dominant_activity, :mean_valence, "
                ":mean_arousal, :n_frames_with_face)",
                event.model_dump(),
            )
        )

    async def rollups(self, since_ts: float, until_ts: float) -> list[PresenceRollup]:
        """Returns the rollups with `window_start` in `[since_ts, until_ts]`, oldest first.

        Each rollup carries `ts` equal to its `window_start`.
        """
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM presence_rollup WHERE window_start BETWEEN ? AND ? "
                "ORDER BY window_start",
                (since_ts, until_ts),
            ).fetchall()
        )
        return [PresenceRollup(ts=row["window_start"], **row) for row in rows]

    async def latest_rollup(self) -> PresenceRollup | None:
        """Returns the latest rollup, with `ts` set to its `window_start`."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM presence_rollup ORDER BY window_start DESC LIMIT 1"
            ).fetchone()
        )
        return None if row is None else PresenceRollup(ts=row["window_start"], **row)
