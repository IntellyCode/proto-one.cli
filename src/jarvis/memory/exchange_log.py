from jarvis.contracts import ExchangeSummary
from jarvis.memory.database import Database


class ExchangeLog:
    """The `exchange_summaries` table: the summary of the tool calls of each fixed exchange.

    `append` stores one summary under a new row id, so an utterance that answers two exchanges
    keeps both summaries. `after` returns the summaries stored after a row id, each with its row
    id, in row order.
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
                "WHERE id > ? ORDER BY id",
                (cursor,),
            ).fetchall()
        )
        return [
            (
                row["id"],
                ExchangeSummary(
                    ref=row["ref"],
                    conversation_id=row["conversation_id"],
                    ts=row["ts"],
                    summary=row["summary"],
                ),
            )
            for row in rows
        ]
