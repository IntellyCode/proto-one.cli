import time

from jarvis.contracts import ConversationRecord
from jarvis.memory.database import Database


class ConversationStore:
    """The `conversations` table: each conversation's span and maintenance passes."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def open(self, conversation_id: str, started_ts: float) -> None:
        """Stores a new conversation started at `started_ts`."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO conversations (conversation_id, started_ts) VALUES (?, ?)",
                (conversation_id, started_ts),
            )
        )

    async def close(self, conversation_id: str, ended_ts: float, n_turns: int) -> None:
        """Records the end time and turn count of a conversation."""
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE conversations SET ended_ts = ?, n_turns = ? WHERE conversation_id = ?",
                (ended_ts, n_turns, conversation_id),
            )
        )

    async def close_orphans(self, now_ts: float, keep: str | None = None) -> list[str]:
        """Closes every conversation left open, except `keep`, and returns their ids, oldest first.

        Each one ends at the `t_end` of its last turn, or at `now_ts` when it has no turns, and
        its turn count comes from the `turns` table.
        """
        rows = await self._database.run(
            lambda connection: connection.execute(
                "UPDATE conversations SET "
                "ended_ts = COALESCE((SELECT MAX(t_end) FROM turns "
                "WHERE turns.conversation_id = conversations.conversation_id), ?), "
                "n_turns = (SELECT COUNT(*) FROM turns "
                "WHERE turns.conversation_id = conversations.conversation_id) "
                "WHERE ended_ts IS NULL AND conversation_id IS NOT ? "
                "RETURNING conversation_id, started_ts",
                (now_ts, keep),
            ).fetchall()
        )
        return [row["conversation_id"] for row in sorted(rows, key=lambda row: row["started_ts"])]

    async def mark_ingested(self, conversation_id: str) -> None:
        """Stamps the conversation as ingested by the sleep agent now."""
        await self._stamp("ingested_ts", conversation_id)

    async def mark_captured(self, conversation_id: str) -> None:
        """Stamps the conversation as captured by the lessons consolidator now."""
        await self._stamp("captured_ts", conversation_id)

    async def previous(self) -> ConversationRecord | None:
        """Returns the most recently ended conversation, or None before the first one ends."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM conversations WHERE ended_ts IS NOT NULL "
                "ORDER BY ended_ts DESC LIMIT 1"
            ).fetchone()
        )
        return None if row is None else ConversationRecord.model_validate(dict(row))

    async def since(self, ts: float) -> list[ConversationRecord]:
        """Returns the conversations started at or after `ts`, oldest first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM conversations WHERE started_ts >= ? ORDER BY started_ts", (ts,)
            ).fetchall()
        )
        return [ConversationRecord.model_validate(dict(row)) for row in rows]

    async def pending_ingest(self) -> list[ConversationRecord]:
        """Returns the ended conversations with turns that await the sleep agent, oldest first."""
        return await self._pending("ingested_ts")

    async def pending_capture(self) -> list[ConversationRecord]:
        """Returns the ended conversations with turns that await the consolidator, oldest first."""
        return await self._pending("captured_ts")

    async def _pending(self, column: str) -> list[ConversationRecord]:
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT * FROM conversations WHERE ended_ts IS NOT NULL AND n_turns > 0 "
                f"AND {column} IS NULL ORDER BY started_ts"
            ).fetchall()
        )
        return [ConversationRecord.model_validate(dict(row)) for row in rows]

    async def _stamp(self, column: str, conversation_id: str) -> None:
        await self._database.run(
            lambda connection: connection.execute(
                f"UPDATE conversations SET {column} = ? WHERE conversation_id = ?",
                (time.time(), conversation_id),
            )
        )
