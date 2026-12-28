import math
import time

from jarvis.contracts import Notice
from jarvis.memory.database import Database

PREFIX = "notice:"


class NoticeStore:
    """The `proposals` table as the record of notices, one row per key.

    A row's `outcome` is `deferred` while its notice waits and `delivered` once told. The rows
    of this store carry `notice:` in their `proposal_id`; a `delivered` source ref of any row
    counts as told.
    """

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
                "INSERT INTO proposals (proposal_id, source, source_ref, priority, text, "
                "created_ts, expires_ts, outcome) VALUES (?, ?, ?, 2, ?, ?, ?, 'deferred') "
                "ON CONFLICT(proposal_id) DO UPDATE SET text = excluded.text",
                (
                    PREFIX + notice.key,
                    notice.kind,
                    notice.key,
                    notice.text,
                    notice.ts,
                    math.inf if notice.expires_ts is None else notice.expires_ts,
                ),
            )
            return True

        return await self._database.run(write)

    async def waiting(self) -> list[Notice]:
        """Returns the waiting notices, oldest first, the lapsed ones included."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM proposals WHERE outcome = 'deferred' AND proposal_id LIKE ? "
                "ORDER BY created_ts, rowid",
                (PREFIX + "%",),
            ).fetchall()
        )
        return [
            Notice(
                ts=row["created_ts"],
                key=row["source_ref"],
                kind=row["source"],
                text=row["text"],
                expires_ts=None if math.isinf(row["expires_ts"]) else row["expires_ts"],
            )
            for row in rows
        ]

    async def told(self, keys: list[str]) -> None:
        """Marks the notices of `keys` told."""
        now = time.time()
        await self._database.run(
            lambda connection: connection.executemany(
                "UPDATE proposals SET outcome = 'delivered', resolved_ts = ? WHERE proposal_id = ?",
                [(now, PREFIX + key) for key in keys],
            )
        )

    async def told_keys(self, keys: list[str]) -> set[str]:
        """Returns the keys of `keys` that are told."""
        return await self._database.run(lambda connection: _told(connection, keys))


def _told(connection, keys: list[str]) -> set[str]:
    marks = ",".join("?" * len(keys))
    rows = connection.execute(
        f"SELECT source_ref FROM proposals WHERE outcome = 'delivered' AND source_ref IN ({marks})",
        keys,
    ).fetchall()
    return {row["source_ref"] for row in rows}
