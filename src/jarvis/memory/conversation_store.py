import sqlite3
import time
from typing import Literal, get_args

from loguru import logger

from jarvis.contracts import ConversationRecord
from jarvis.memory.database import Database

type PassName = Literal["ingest", "capture"]
PASS_NAMES: tuple[PassName, ...] = get_args(PassName.__value__)


class ConversationStore:
    """The `conversations` table: each conversation's span and maintenance passes.

    Each end pass, `ingest` and `capture`, keeps its failure count, its retry time and its parked
    time in the `<name>_attempts`, `<name>_retry_ts` and `<name>_parked_ts` columns.
    """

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

    async def close(self, conversation_id: str, ended_ts: float, n_turns: int) -> None:
        """Records the end time and turn count of a conversation."""
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE conversations SET ended_ts = ?, n_turns = ? WHERE conversation_id = ?",
                (ended_ts, n_turns, conversation_id),
            )
        )
        logger.debug("Conversation closed: conv={} turns={}", conversation_id, n_turns)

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
        """Returns the ended conversations with turns that await the sleep agent, oldest first.

        A conversation whose ingest is parked, or waits for its retry time, is left out.
        """
        return await self._pending("ingested_ts", "ingest")

    async def pending_capture(self) -> list[ConversationRecord]:
        """Returns the ended conversations with turns that await the consolidator, oldest first.

        A conversation whose capture is parked, or waits for its retry time, is left out.
        """
        return await self._pending("captured_ts", "capture")

    async def failed(self, name: PassName, conversation_id: str) -> int:
        """Counts one failed `name` pass over the conversation and returns its failures so far."""
        row = await self._database.run(
            lambda connection: connection.execute(
                f"UPDATE conversations SET {name}_attempts = {name}_attempts + 1 "
                f"WHERE conversation_id = ? RETURNING {name}_attempts",
                (conversation_id,),
            ).fetchone()
        )
        return row[0]

    async def defer(self, name: PassName, conversation_id: str, retry_ts: float) -> None:
        """Holds the conversation's `name` pass until `retry_ts`."""
        await self._database.run(
            lambda connection: connection.execute(
                f"UPDATE conversations SET {name}_retry_ts = ? WHERE conversation_id = ?",
                (retry_ts, conversation_id),
            )
        )

    async def park(self, name: PassName, conversation_id: str) -> None:
        """Parks the conversation's `name` pass now; a parked pass waits for `rearm`."""
        await self._stamp(f"{name}_parked_ts", conversation_id)

    async def rearm(self, attempts: int) -> list[str]:
        """Returns every parked ingest and capture to its queue with `attempts` failures counted.

        Returns:
            The ids of the conversations with a pass rearmed, oldest first.
        """

        def run(connection: sqlite3.Connection) -> set[str]:
            ids: set[str] = set()
            for name in PASS_NAMES:
                rows = connection.execute(
                    f"UPDATE conversations SET {name}_parked_ts = NULL, {name}_retry_ts = NULL, "
                    f"{name}_attempts = ? WHERE {name}_parked_ts IS NOT NULL "
                    "RETURNING conversation_id",
                    (attempts,),
                ).fetchall()
                ids.update(row[0] for row in rows)
            return ids

        ids = await self._database.run(run)
        return sorted(ids)

    async def _pending(self, column: str, name: PassName) -> list[ConversationRecord]:
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT * FROM conversations WHERE ended_ts IS NOT NULL AND n_turns > 0 "
                f"AND {column} IS NULL AND {name}_parked_ts IS NULL "
                f"AND COALESCE({name}_retry_ts, 0) <= ? ORDER BY started_ts",
                (time.time(),),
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
