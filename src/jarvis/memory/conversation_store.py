from loguru import logger

from jarvis.contracts import ConversationRecord
from jarvis.memory.database import Database


class ConversationStore:
    """The `conversations` table: each conversation's span."""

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
        logger.debug("Conversation opened: conv={}", conversation_id)

    async def close(self, conversation_id: str, ended_ts: float) -> None:
        """Records the end time of a conversation."""
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE conversations SET ended_ts = ? WHERE conversation_id = ?",
                (ended_ts, conversation_id),
            )
        )
        logger.debug("Conversation closed: conv={}", conversation_id)

    async def close_orphans(self, now_ts: float, keep: str | None = None) -> list[str]:
        """Closes every conversation left open, except `keep`, and returns their ids, oldest first.

        Each one ends at the `t_end` of its last turn, or at `now_ts` when it has no turns.
        """
        rows = await self._database.run(
            lambda connection: connection.execute(
                "UPDATE conversations SET "
                "ended_ts = COALESCE((SELECT MAX(t_end) FROM turns "
                "WHERE turns.conversation_id = conversations.conversation_id), ?) "
                "WHERE ended_ts IS NULL AND conversation_id IS NOT ? "
                "RETURNING conversation_id, started_ts",
                (now_ts, keep),
            ).fetchall()
        )
        return [row["conversation_id"] for row in sorted(rows, key=lambda row: row["started_ts"])]

    async def previous(self) -> ConversationRecord | None:
        """Returns the most recently ended conversation, or None before the first one ends."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM conversations WHERE ended_ts IS NOT NULL "
                "ORDER BY ended_ts DESC LIMIT 1"
            ).fetchone()
        )
        return None if row is None else ConversationRecord.model_validate(dict(row))
