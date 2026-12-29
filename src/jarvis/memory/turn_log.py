import bisect
import json
import sqlite3

from loguru import logger

from jarvis.contracts import TurnRecord
from jarvis.memory.database import Database

TURN_COLUMNS = (
    "turn_id",
    "conversation_id",
    "speaker",
    "channel",
    "t_start",
    "t_end",
    "text",
    "was_interrupted",
    "interrupted_at_fraction",
    "latency_to_first_audio_ms",
    "stt_mean_confidence",
    "end_of_turn_mode",
    "created_ts",
    "utterance_id",
    "raw_text",
    "off_record",
    "source",
    "opener_text",
)

CORRECTION_COLUMNS = (
    "turn_id",
    "raw_span",
    "term",
    "method",
    "cost",
    "start_ts",
    "end_ts",
)


class TurnLog:
    """The `turns` table, with each turn's lexicon corrections in `corrections`.

    `begin_off_record(conversation_id)` opens an off-the-record span, a flag of the conversation's
    row: every turn appended to that conversation is stored off the record until `end_off_record`,
    across reloads and restarts. `set_off_record` marks a stored turn.

    The latest conversation read or written is served from memory.
    """

    def __init__(self, database: Database) -> None:
        self._database = database
        self._cached: tuple[str, list[TurnRecord]] | None = None

    async def begin_off_record(self, conversation_id: str) -> None:
        """Opens the off-the-record span of `conversation_id`."""
        await self._span(conversation_id, True)

    async def end_off_record(self, conversation_id: str) -> None:
        """Ends the off-the-record span of `conversation_id`."""
        await self._span(conversation_id, False)

    async def off_record_in(self, conversation_id: str) -> bool:
        """Returns whether `conversation_id` is inside an off-the-record span."""
        return await self._database.run(lambda connection: _spanned(connection, conversation_id))

    async def append(self, record: TurnRecord) -> None:
        """Stores `record` and its corrections in one transaction.

        A turn of a conversation inside an off-the-record span is stored off the record. The
        conversation held in memory gains the turn as its row reads back.
        """
        stored = await self._database.run(lambda connection: _insert(connection, record))
        logger.debug(
            "Turn appended: turn={} conv={} chars={}",
            stored.turn_id,
            stored.conversation_id,
            len(stored.text),
        )
        if self._cached is not None and self._cached[0] == record.conversation_id:
            turns = self._cached[1]
            at = bisect.bisect_right(turns, record.t_start, key=lambda turn: turn.t_start)
            turns.insert(at, stored)

    def forget_cached(self) -> None:
        """Drops the conversation held in memory; the next read selects it from the database."""
        self._cached = None

    async def get(self, turn_id: str) -> TurnRecord | None:
        """Returns the turn with `turn_id`, or None when it is absent."""
        turns = await self._select("turn_id = :turn_id", {"turn_id": turn_id})
        return turns[0] if turns else None

    async def conversation(self, conversation_id: str) -> list[TurnRecord]:
        """Returns the turns of one conversation in start order."""
        if self._cached is not None and self._cached[0] == conversation_id:
            return list(self._cached[1])
        turns = await self._select(
            "conversation_id = :conversation_id ORDER BY t_start",
            {"conversation_id": conversation_id},
        )
        self._cached = (conversation_id, list(turns))
        return turns

    async def recent(self, n: int, before_ts: float | None = None) -> list[TurnRecord]:
        """Returns the last `n` turns that start before `before_ts` when set, oldest first."""
        turns = await self._select(
            "(:before IS NULL OR t_start < :before) ORDER BY t_start DESC LIMIT :n",
            {"before": before_ts, "n": n},
        )
        return turns[::-1]

    async def earliest_after(self, ts: float, limit: int) -> list[TurnRecord]:
        """Returns the earliest `limit` turns on the record after `ts`, in start order."""
        return await self._select(
            "t_start > :ts AND off_record = 0 ORDER BY t_start LIMIT :limit",
            {"ts": ts, "limit": limit},
        )

    async def between(
        self, start: float, end: float, limit: int | None = None, owner_only: bool = False
    ) -> list[TurnRecord]:
        """Returns the turns on the record with `start` <= t_start < `end`, in start order.

        `limit` caps the count of turns read; None reads every turn in the span. `owner_only`
        keeps the owner's turns alone.
        """
        return await self._select(
            "t_start >= :start AND t_start < :end AND off_record = 0 "
            "AND (:owner_only = 0 OR speaker = 'user') ORDER BY t_start LIMIT :limit",
            {
                "start": start,
                "end": end,
                "owner_only": owner_only,
                "limit": -1 if limit is None else limit,
            },
        )

    async def owner_words(self, since: float) -> tuple[int, int, float | None, float | None]:
        """Returns the owner's turns on the record from `since`.

        The tuple holds their count, the sum of their text lengths in characters, and the starts
        of the first and the last of them, None when there are none.
        """
        return await self._database.run(
            lambda connection: tuple(
                connection.execute(
                    "SELECT COUNT(*), COALESCE(SUM(length(text)), 0), MIN(t_start), MAX(t_start) "
                    "FROM turns WHERE t_start >= :since AND off_record = 0 AND speaker = 'user'",
                    {"since": since},
                ).fetchone()
            )
        )

    async def containing(
        self, words: list[str], start: float, end: float, limit: int
    ) -> list[TurnRecord]:
        """Returns up to `limit` turns on the record whose text holds every word, newest first.

        A word matches anywhere in the text, case folded, and the turns are those with
        `start` <= t_start < `end`.
        """
        clause, parameters = words_clause("text", words)
        return await self._select(
            f"t_start >= :start AND t_start < :end AND off_record = 0 AND {clause} "
            "ORDER BY t_start DESC LIMIT :limit",
            {"start": start, "end": end, "limit": limit, **parameters},
        )

    async def count_containing(self, words: list[str], start: float, end: float) -> int:
        """Returns how many turns on the record hold every word, in the span of `containing`."""
        clause, parameters = words_clause("text", words)
        return await self._database.run(
            lambda connection: connection.execute(
                "SELECT COUNT(*) FROM turns WHERE t_start >= :start AND t_start < :end "
                f"AND off_record = 0 AND {clause}",
                {"start": start, "end": end, **parameters},
            ).fetchone()[0]
        )

    async def last_user_turn(self) -> TurnRecord | None:
        """Returns the most recent turn spoken or typed by the user."""
        turns = await self._select("speaker = 'user' ORDER BY t_start DESC LIMIT 1", {})
        return turns[0] if turns else None

    async def set_off_record(self, turn_id: str) -> bool:
        """Marks the turn as spoken off the record; returns whether a row changed."""
        changed = await self._database.run(
            lambda connection: (
                connection.execute(
                    "UPDATE turns SET off_record = 1 WHERE turn_id = :turn_id AND off_record = 0",
                    {"turn_id": turn_id},
                ).rowcount
                > 0
            )
        )
        self.forget_cached()
        return changed

    async def _span(self, conversation_id: str, off_record: bool) -> None:
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE conversations SET off_record = ? WHERE conversation_id = ?",
                (off_record, conversation_id),
            )
        )

    async def _select(self, where: str, parameters: dict) -> list[TurnRecord]:
        return await self._database.run(lambda connection: _turns(connection, where, parameters))


def words_clause(column: str, words: list[str]) -> tuple[str, dict[str, str]]:
    """Returns the SQL condition that `column` holds every one of `words`, and its parameters.

    Both sides are case folded by the `casefold` function the connection registers, so the match
    covers every alphabet; an empty `words` matches every row.
    """
    parameters = {f"word{index}": word.casefold() for index, word in enumerate(words)}
    clauses = [f"instr(casefold({column}), :word{index}) > 0" for index in range(len(words))]
    return " AND ".join(clauses) or "1", parameters


def _spanned(connection: sqlite3.Connection, conversation_id: str) -> bool:
    row = connection.execute(
        "SELECT off_record FROM conversations WHERE conversation_id = ?", (conversation_id,)
    ).fetchone()
    return row is not None and bool(row["off_record"])


def _insert(connection: sqlite3.Connection, record: TurnRecord) -> TurnRecord:
    turn = record.model_dump(include=set(TURN_COLUMNS))
    turn["off_record"] = record.off_record or _spanned(connection, record.conversation_id)
    connection.execute(
        f"INSERT INTO turns ({', '.join(TURN_COLUMNS)}) "
        f"VALUES ({', '.join(':' + column for column in TURN_COLUMNS)})",
        turn,
    )
    connection.executemany(
        f"INSERT INTO corrections ({', '.join(CORRECTION_COLUMNS)}) "
        f"VALUES ({', '.join(':' + column for column in CORRECTION_COLUMNS)})",
        [
            {**correction.model_dump(), "turn_id": record.turn_id}
            for correction in record.corrections
        ],
    )
    return _turns(connection, "turn_id = :turn_id", {"turn_id": record.turn_id})[0]


def _turns(connection: sqlite3.Connection, where: str, parameters: dict) -> list[TurnRecord]:
    rows = connection.execute(f"SELECT * FROM turns WHERE {where}", parameters).fetchall()
    turn_ids = json.dumps([row["turn_id"] for row in rows])
    corrections: dict[str, list[dict]] = {}
    for correction in connection.execute(
        "SELECT * FROM corrections WHERE turn_id IN (SELECT value FROM json_each(?)) "
        "ORDER BY rowid",
        (turn_ids,),
    ):
        corrections.setdefault(correction["turn_id"], []).append(dict(correction))
    return [
        TurnRecord.model_validate({**row, "corrections": corrections.get(row["turn_id"], [])})
        for row in rows
    ]
