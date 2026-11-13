import time

from jarvis.memory.database import Database


class KvStore:
    """The `kv` table: string values by key, each stamped with its last update time."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def get(self, key: str) -> str | None:
        """Returns the value stored under `key`, or None when the key is absent."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT value FROM kv WHERE key = ?", (key,)
            ).fetchone()
        )
        return None if row is None else row["value"]

    async def set(self, key: str, value: str) -> None:
        """Stores `value` under `key`, replacing any earlier value."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT OR REPLACE INTO kv (key, value, updated_ts) VALUES (?, ?, ?)",
                (key, value, time.time()),
            )
        )
