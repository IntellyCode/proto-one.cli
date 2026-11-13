import sqlite3

import numpy as np

from jarvis.contracts import Place
from jarvis.memory.database import Database


class PlaceStore:
    """The `places` table: paths Jarvis found, with one line each and their use."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def put(self, path: str, what: str, vector: np.ndarray, now: float) -> None:
        """Stores the place, refreshing a stored path.

        A stored path takes the new `what`, `vector` and `last_used_ts`, gains one use and
        clears `stale_ts`. A new path stores with one use at `now`.
        """
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO places (path, what, vector, last_used_ts, uses, created_ts, stale_ts) "
                "VALUES (?, ?, ?, ?, 1, ?, NULL) "
                "ON CONFLICT(path) DO UPDATE SET what = excluded.what, "
                "vector = excluded.vector, last_used_ts = excluded.last_used_ts, "
                "uses = places.uses + 1, stale_ts = NULL",
                (path, what, vector.astype(np.float32).tobytes(), now, now),
            )
        )

    async def all(self) -> list[tuple[Place, np.ndarray | None]]:
        """Returns every stored place with its vector, oldest first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM places ORDER BY created_ts"
            ).fetchall()
        )
        return [(_place(row), _vector(row["vector"])) for row in rows]

    async def used(self, paths: list[str], now: float) -> None:
        """Stamps each of `paths` as used at `now`, adds one use and clears `stale_ts`."""
        await self._database.run(
            lambda connection: connection.executemany(
                "UPDATE places SET last_used_ts = ?, uses = uses + 1, stale_ts = NULL "
                "WHERE path = ?",
                [(now, path) for path in paths],
            )
        )

    async def present(self, paths: list[str]) -> None:
        """Clears `stale_ts` on each of `paths`."""
        await self._database.run(
            lambda connection: connection.executemany(
                "UPDATE places SET stale_ts = NULL WHERE path = ?",
                [(path,) for path in paths],
            )
        )

    async def stale(self, path: str, now: float) -> None:
        """Stamps the place with `path` as found gone at `now`.

        A place already stamped keeps its first time.
        """
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE places SET stale_ts = ? WHERE path = ? AND stale_ts IS NULL", (now, path)
            )
        )

    async def count(self) -> int:
        """Returns the number of stored places."""
        row = await self._database.run(
            lambda connection: connection.execute("SELECT COUNT(*) FROM places").fetchone()
        )
        return row[0]


def _place(row: sqlite3.Row) -> Place:
    return Place.model_validate({**row})


def _vector(blob: bytes | None) -> np.ndarray | None:
    return None if blob is None else np.frombuffer(blob, dtype=np.float32)
