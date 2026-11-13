from jarvis.contracts import Briefing
from jarvis.memory.database import Database


class BriefingStore:
    """The `briefings` table: one morning briefing per local day."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def put(self, briefing: Briefing) -> None:
        """Stores `briefing`, replacing the stored briefing of its day."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT OR REPLACE INTO briefings (day, text, created_ts, offered_ts, read_ts) "
                "VALUES (:day, :text, :created_ts, :offered_ts, :read_ts)",
                briefing.model_dump(),
            )
        )

    async def get(self, day: str) -> Briefing | None:
        """Returns the briefing of `day`, or None when it is absent."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM briefings WHERE day = ?", (day,)
            ).fetchone()
        )
        return None if row is None else Briefing.model_validate({**row})

    async def latest(self) -> Briefing | None:
        """Returns the most recently written briefing, or None when none exists."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM briefings ORDER BY created_ts DESC LIMIT 1"
            ).fetchone()
        )
        return None if row is None else Briefing.model_validate({**row})

    async def offer(self, day: str, now: float) -> bool:
        """Stamps the briefing of `day` as offered at `now` when it is unoffered.

        Returns whether a row changed.
        """
        cursor = await self._database.run(
            lambda connection: connection.execute(
                "UPDATE briefings SET offered_ts = ? WHERE day = ? AND offered_ts IS NULL",
                (now, day),
            )
        )
        return cursor.rowcount > 0

    async def read(self, day: str, now: float) -> None:
        """Stamps the briefing of `day` as read at `now`."""
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE briefings SET read_ts = ? WHERE day = ?", (now, day)
            )
        )
