import sqlite3

from jarvis.contracts import Thought, ThoughtFate, ThoughtOutcome, ThoughtTarget
from jarvis.memory.database import Database
from jarvis.memory.read_back import verify
from jarvis.memory.stored_thought import StoredThought

THOUGHT_COLUMNS = (
    "thought_id",
    "conversation_id",
    "level",
    "text",
    "grounds",
    "as_of_turn_id",
    "fate",
    "created_ts",
)


class ThoughtStore:
    """The `thoughts` table: one row per thought System 2 passed, with its fate and labels.

    Every write reads back its row before the commit.
    """

    def __init__(self, database: Database) -> None:
        self._database = database

    async def add(self, thought: Thought) -> None:
        """Stores `thought` with unset fate timestamp, voiced turn, outcome and target.

        Raises:
            sqlite3.IntegrityError: The conversation is absent from `conversations` or the
                thought id is stored.
            LostWriteError: The stored row differs from `thought` on read-back.
        """
        await self._database.run(lambda connection: _add(connection, thought))

    async def set_fate(
        self, thought_id: str, fate: ThoughtFate, ts: float, voiced_turn_id: str | None = None
    ) -> None:
        """Sets the fate of a thought at `ts`, with `voiced_turn_id` the turn that voiced it.

        Raises:
            LostWriteError: The stored row differs on read-back.
        """
        await self._database.run(
            lambda connection: _update(
                connection,
                thought_id,
                {"fate": fate, "fate_ts": ts, "voiced_turn_id": voiced_turn_id},
            )
        )

    async def set_outcome(
        self, thought_id: str, outcome: ThoughtOutcome, target: ThoughtTarget
    ) -> None:
        """Labels a voiced thought with the owner's `outcome` and its `target`.

        Raises:
            LostWriteError: The stored row differs on read-back.
        """
        await self._database.run(
            lambda connection: _update(
                connection, thought_id, {"outcome": outcome, "target": target}
            )
        )

    async def for_conversation(self, conversation_id: str) -> list[StoredThought]:
        """Returns the thoughts of one conversation, oldest first."""
        return await self._select("WHERE conversation_id = ?", (conversation_id,), "ASC", None)

    async def recent(self, n: int) -> list[StoredThought]:
        """Returns the `n` most recently passed thoughts of every conversation, newest first."""
        return await self._select("", (), "DESC", n)

    async def _select(
        self, where: str, args: tuple, direction: str, limit: int | None
    ) -> list[StoredThought]:
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT * FROM thoughts {where} ORDER BY created_ts {direction}, thought_id "
                f"{direction} LIMIT ?",
                (*args, -1 if limit is None else limit),
            ).fetchall()
        )
        return [StoredThought.model_validate({**row}) for row in rows]


def _add(connection: sqlite3.Connection, thought: Thought) -> None:
    row = thought.model_dump()
    connection.execute(
        f"INSERT INTO thoughts ({', '.join(THOUGHT_COLUMNS)}) "
        f"VALUES ({', '.join(':' + column for column in THOUGHT_COLUMNS)})",
        row,
    )
    verify(connection, "thoughts", ("thought_id",), [row])


def _update(connection: sqlite3.Connection, thought_id: str, values: dict) -> None:
    connection.execute(
        f"UPDATE thoughts SET {', '.join(f'{column} = :{column}' for column in values)} "
        "WHERE thought_id = :thought_id",
        {**values, "thought_id": thought_id},
    )
    verify(connection, "thoughts", ("thought_id",), [{"thought_id": thought_id, **values}])
