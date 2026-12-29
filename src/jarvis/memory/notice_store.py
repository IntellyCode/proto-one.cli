import time

from jarvis.contracts import Notice
from jarvis.memory.database import Database


class NoticeStore:
    """The `notices` table: one row per key, waiting until `told_ts` marks it told."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def post(self, notice: Notice) -> bool:
        """Stores `notice` as waiting, or gives its waiting row the new text.

        Returns False for a told key, which stays as it is.
        """

        def write(connection) -> bool:
            if _told(connection, [notice.key]):
                return False
            connection.execute(
                "INSERT INTO notices (key, kind, text, ts, expires_ts) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET text = excluded.text",
                (notice.key, notice.kind, notice.text, notice.ts, notice.expires_ts),
            )
            return True

        return await self._database.run(write)

    async def waiting(self) -> list[Notice]:
        """Returns the waiting notices, oldest first, the lapsed ones included."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT key, kind, text, ts, expires_ts FROM notices WHERE told_ts IS NULL "
                "ORDER BY ts, rowid"
            ).fetchall()
        )
        return [Notice.model_validate(dict(row)) for row in rows]

    async def told(self, keys: list[str]) -> None:
        """Marks the notices of `keys` told."""
        now = time.time()
        await self._database.run(
            lambda connection: connection.executemany(
                "UPDATE notices SET told_ts = ? WHERE key = ?", [(now, key) for key in keys]
            )
        )

    async def told_keys(self, keys: list[str]) -> set[str]:
        """Returns the keys of `keys` that are told."""
        return await self._database.run(lambda connection: _told(connection, keys))


def _told(connection, keys: list[str]) -> set[str]:
    marks = ",".join("?" * len(keys))
    rows = connection.execute(
        f"SELECT key FROM notices WHERE told_ts IS NOT NULL AND key IN ({marks})", keys
    ).fetchall()
    return {row["key"] for row in rows}
