import sqlite3

from jarvis.contracts import ExchangeSummary
from jarvis.memory.database import Database
from jarvis.memory.turn_log import words_clause

ON_RECORD = (
    "exchange_summaries.ref NOT IN (SELECT turn_id FROM turns WHERE off_record = 1 "
    "UNION SELECT utterance_id FROM turns WHERE off_record = 1 AND utterance_id IS NOT NULL)"
)


class ExchangeLog:
    """The `exchange_summaries` table: the summary of the tool calls of each fixed exchange.

    `ref` names the turn or the utterance the exchange answers. `append` stores one summary under
    a new row id, so an utterance that answers two exchanges keeps both summaries. `after` returns
    the summaries stored after a row id, each with its row id, in row order. `between` returns the
    summaries stamped in a span, in time order. Both leave out the summaries of off-the-record
    turns, found by a turn id or an utterance id equal to `ref`.
    """

    def __init__(self, database: Database) -> None:
        self._database = database

    async def append(self, summary: ExchangeSummary) -> None:
        """Stores `summary` under a new row id."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO exchange_summaries (ref, conversation_id, ts, summary) "
                "VALUES (?, ?, ?, ?)",
                (summary.ref, summary.conversation_id, summary.ts, summary.summary),
            )
        )

    async def after(self, cursor: int) -> list[tuple[int, ExchangeSummary]]:
        """Returns the summaries above row id `cursor`, each with its row id, in row order."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT id, ref, conversation_id, ts, summary FROM exchange_summaries "
                f"WHERE id > ? AND {ON_RECORD} ORDER BY id",
                (cursor,),
            ).fetchall()
        )
        return [(row["id"], _summary(row)) for row in rows]

    async def between(self, start: float, end: float) -> list[ExchangeSummary]:
        """Returns the summaries with `start` <= ts < `end`, in time order."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT ref, conversation_id, ts, summary FROM exchange_summaries "
                f"WHERE ts >= ? AND ts < ? AND {ON_RECORD} ORDER BY ts, id",
                (start, end),
            ).fetchall()
        )
        return [_summary(row) for row in rows]

    async def containing(
        self, words: list[str], start: float, end: float, limit: int
    ) -> list[ExchangeSummary]:
        """Returns up to `limit` summaries whose text holds every word, newest first."""
        clause, parameters = words_clause("summary", words)
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT ref, conversation_id, ts, summary FROM exchange_summaries "
                f"WHERE ts >= :start AND ts < :end AND {ON_RECORD} AND {clause} "
                "ORDER BY ts DESC, id DESC LIMIT :limit",
                {"start": start, "end": end, "limit": limit, **parameters},
            ).fetchall()
        )
        return [_summary(row) for row in rows]

    async def count_containing(self, words: list[str], start: float, end: float) -> int:
        """Returns how many summaries hold every word, in the same span as `containing`."""
        clause, parameters = words_clause("summary", words)
        return await self._database.run(
            lambda connection: connection.execute(
                "SELECT COUNT(*) FROM exchange_summaries "
                f"WHERE ts >= :start AND ts < :end AND {ON_RECORD} AND {clause}",
                {"start": start, "end": end, **parameters},
            ).fetchone()[0]
        )


def _summary(row: sqlite3.Row) -> ExchangeSummary:
    return ExchangeSummary(
        ref=row["ref"],
        conversation_id=row["conversation_id"],
        ts=row["ts"],
        summary=row["summary"],
    )
