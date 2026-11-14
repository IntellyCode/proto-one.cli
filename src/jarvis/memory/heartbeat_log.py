import json
import sqlite3

from jarvis.contracts import HeartbeatRecord
from jarvis.memory.database import Database


class HeartbeatLog:
    """The `heartbeat_log` table: one row per heartbeat tick, with its gist draft as JSON."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def append(self, record: HeartbeatRecord) -> None:
        """Stores `record`."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO heartbeat_log (tick_id, tick_type, ts, page, outcome, summary, "
                "question, importance, proposal_id, cost_usd, ingested, gist, gist_ingested, "
                "prediction_id, appraisal_id) VALUES (:tick_id, :tick_type, :ts, :page, :outcome, "
                ":summary, :question, :importance, :proposal_id, :cost_usd, :ingested, :gist, "
                ":gist_ingested, :prediction_id, :appraisal_id)",
                {
                    **record.model_dump(),
                    "gist": None if record.gist is None else record.gist.model_dump_json(),
                },
            )
        )

    async def last_read(self, page: str) -> float | None:
        """Returns the time of the latest tick on `page`, or None for an unread page."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT MAX(ts) AS ts FROM heartbeat_log WHERE page = ?", (page,)
            ).fetchone()
        )
        return row["ts"]

    async def last_reads(self, pages: list[str]) -> dict[str, float]:
        """Returns the time of the latest tick on each read page of `pages`, by page."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT page, MAX(ts) AS ts FROM heartbeat_log "
                "WHERE page IN (SELECT value FROM json_each(?)) GROUP BY page",
                (json.dumps(pages),),
            ).fetchall()
        )
        return {row["page"]: row["ts"] for row in rows}

    async def uningested(self) -> list[HeartbeatRecord]:
        """Returns the findings awaiting the sleep agent, oldest first."""
        return await self._select("outcome = 'finding' AND ingested = 0")

    async def pending_gists(self) -> list[HeartbeatRecord]:
        """Returns the ticks with a gist draft awaiting the gist job, oldest first."""
        return await self._select("gist IS NOT NULL AND gist_ingested = 0")

    async def since(self, ts: float) -> list[HeartbeatRecord]:
        """Returns the ticks at or after `ts`, oldest first."""
        return await self._select("ts >= ?", (ts,))

    async def mark_ingested(self, ids: list[str]) -> None:
        """Marks the ticks with `ids` as ingested into long-term memory."""
        await self._mark("ingested", ids)

    async def mark_gists_ingested(self, ids: list[str]) -> None:
        """Marks the gist drafts of the ticks with `ids` as ingested by the gist job."""
        await self._mark("gist_ingested", ids)

    async def _select(self, where: str, parameters: tuple = ()) -> list[HeartbeatRecord]:
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT * FROM heartbeat_log WHERE {where} ORDER BY ts", parameters
            ).fetchall()
        )
        return [_record(row) for row in rows]

    async def _mark(self, column: str, ids: list[str]) -> None:
        await self._database.run(
            lambda connection: connection.execute(
                f"UPDATE heartbeat_log SET {column} = 1 "
                "WHERE tick_id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            )
        )


def _record(row: sqlite3.Row) -> HeartbeatRecord:
    return HeartbeatRecord.model_validate(
        {**row, "gist": None if row["gist"] is None else json.loads(row["gist"])}
    )
