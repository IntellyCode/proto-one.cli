import bisect
import json
import sqlite3

import numpy as np
from loguru import logger

from jarvis.contracts import Channel, Speaker, TurnRecord
from jarvis.ids import new_id
from jarvis.memory.database import Database
from jarvis.memory.embedder import Embedder
from jarvis.memory.kept_turns import kept_turns
from jarvis.memory.read_back import verify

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
    "bridge_source",
    "bridge_text",
    "task_id",
    "user_valence",
    "user_arousal",
    "affect_conf",
    "injected_ids",
    "created_ts",
    "utterance_id",
    "raw_text",
    "person_id",
    "addressee_id",
    "off_record",
)

EVENT_COLUMNS = (
    "event_id",
    "turn_id",
    "utterance_id",
    "raw_span",
    "term_id",
    "alias_id",
    "cost",
    "method",
    "start_ts",
    "end_ts",
    "ts",
)

class TurnLog:
    """The `turns` table, with each turn indexed in `turn_vec` and `turn_fts`.

    A turn's lexicon corrections live in `lexicon_events` and its humour attempts in
    `humour_attempts`; every read returns them on the `TurnRecord`. A user turn carries the
    `person_id` of its speaker and an assistant turn the `addressee_id` of the person it answers.
    `on_record`, `since`, `after`, `earliest_after` and `answered_since` return kept turns only:
    spoken on the record and outside the source turns of forgotten memories. `withheld` names the
    stored turns among a list that memory leaves out. `set_off_record` marks a turn spoken off the
    record.
    `begin_off_record(conversation_id)` opens an off-the-record span: every turn appended to that
    conversation is marked off the record until `end_off_record`; `off_record_in` tells whether a
    conversation is inside the span.

    The latest conversation read or written is served from memory while no pass transaction is
    open; `on_record` reads the database.
    """

    def __init__(self, database: Database, embedder: Embedder) -> None:
        self._database = database
        self._embedder = embedder
        self._cached: tuple[str, list[TurnRecord]] | None = None
        self._off_record_in: str | None = None

    def begin_off_record(self, conversation_id: str) -> None:
        """Marks every turn appended to `conversation_id` off the record, until the span ends."""
        self._off_record_in = conversation_id

    def end_off_record(self) -> None:
        """Ends the off-the-record span."""
        self._off_record_in = None

    def off_record_in(self, conversation_id: str) -> bool:
        """Returns whether `conversation_id` is inside the off-the-record span."""
        return self._off_record_in == conversation_id

    async def append(self, record: TurnRecord) -> None:
        """Stores `record` with its indexes, corrections and humour attempts in one transaction.

        The conversation held in memory gains the turn as its row reads back.

        Raises:
            LostWriteError: The stored turn, its embedding, a correction or a humour attempt
                differs from its row on read-back.
        """
        if self.off_record_in(record.conversation_id):
            record = record.model_copy(update={"off_record": True})
        vector = (await self._embedder.documents([record.text]))[0]
        stored = await self._database.run(lambda connection: _insert(connection, record, vector))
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
        if (
            self._cached is not None
            and self._cached[0] == conversation_id
            and not self._database.in_transaction
        ):
            return list(self._cached[1])
        turns = await self._select(
            "conversation_id = :conversation_id ORDER BY t_start",
            {"conversation_id": conversation_id},
        )
        if not self._database.in_transaction:
            self._cached = (conversation_id, list(turns))
        return turns

    async def on_record(self, conversation_id: str) -> list[TurnRecord]:
        """Returns the conversation's kept turns in time order.

        Kept turns are spoken on the record and outside the source turns of forgotten memories.
        """
        return await self._select(
            f"conversation_id = :conversation_id AND {kept_turns('turns')} ORDER BY t_start",
            {"conversation_id": conversation_id},
        )

    async def recent(self, n: int, before_ts: float | None = None) -> list[TurnRecord]:
        """Returns the last `n` turns that start before `before_ts` when set, oldest first."""
        turns = await self._select(
            "(:before IS NULL OR t_start < :before) ORDER BY t_start DESC LIMIT :n",
            {"before": before_ts, "n": n},
        )
        return turns[::-1]

    async def since(
        self,
        ts: float,
        channel: Channel = "voice",
        speaker: Speaker = "user",
        inclusive: bool = False,
    ) -> list[TurnRecord]:
        """Returns the kept turns of `channel` and `speaker` that start after `ts`, in start order.

        With `inclusive`, the turns that start at `ts` join them.
        """
        operator = ">=" if inclusive else ">"
        return await self._select(
            f"t_start {operator} :ts AND channel = :channel AND speaker = :speaker "
            f"AND {kept_turns('turns')} ORDER BY t_start",
            {"ts": ts, "channel": channel, "speaker": speaker},
        )

    async def after(self, ts: float, limit: int) -> list[TurnRecord]:
        """Returns the latest `limit` kept turns that start after `ts`, in start order."""
        turns = await self._select(
            f"t_start > :ts AND {kept_turns('turns')} ORDER BY t_start DESC LIMIT :limit",
            {"ts": ts, "limit": limit},
        )
        return turns[::-1]

    async def earliest_after(self, ts: float, limit: int) -> list[TurnRecord]:
        """Returns the earliest `limit` kept turns that start after `ts`, in start order."""
        return await self._select(
            f"t_start > :ts AND {kept_turns('turns')} ORDER BY t_start LIMIT :limit",
            {"ts": ts, "limit": limit},
        )

    async def last_user_turn(self) -> TurnRecord | None:
        """Returns the most recent turn spoken or typed by the user."""
        turns = await self._select("speaker = 'user' ORDER BY t_start DESC LIMIT 1", {})
        return turns[0] if turns else None

    async def correct_persons(self, persons: dict[str, str]) -> int:
        """Sets the person of each user turn in `persons` (turn id to person id).

        Returns:
            The number of turns changed. A turn id of no user turn changes nothing.

        Raises:
            LostWriteError: A changed turn holds another person on read-back.
        """
        changed = await self._database.run(
            lambda connection: _correct_persons(connection, persons)
        )
        self.forget_cached()
        return changed

    async def answered_since(self, ts: float) -> list[TurnRecord]:
        """Returns the kept assistant turns created after `ts`.

        The returned turns carry injected ids, oldest first.
        """
        return await self._select(
            "speaker = 'assistant' AND created_ts > :ts AND injected_ids != '[]' "
            f"AND {kept_turns('turns')} ORDER BY created_ts",
            {"ts": ts},
        )

    async def withheld(self, turn_ids: list[str]) -> set[str]:
        """Returns the ids among `turn_ids` of stored turns that memory leaves out.

        A withheld turn is spoken off the record or is a source of a forgotten memory.
        """
        if not turn_ids:
            return set()
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT turn_id FROM turns WHERE turn_id IN (SELECT value FROM json_each(:ids)) "
                f"AND NOT ({kept_turns('turns')})",
                {"ids": json.dumps(turn_ids)},
            ).fetchall()
        )
        return {row["turn_id"] for row in rows}

    async def set_off_record(self, turn_id: str) -> bool:
        """Marks the turn as spoken off the record; returns whether a row changed."""
        changed = await self._database.run(
            lambda connection: connection.execute(
                "UPDATE turns SET off_record = 1 WHERE turn_id = :turn_id AND off_record = 0",
                {"turn_id": turn_id},
            ).rowcount
            > 0
        )
        self.forget_cached()
        return changed

    async def _select(self, where: str, parameters: dict) -> list[TurnRecord]:
        return await self._database.run(lambda connection: _turns(connection, where, parameters))


def _insert(connection: sqlite3.Connection, record: TurnRecord, vector: np.ndarray) -> TurnRecord:
    turn = {
        **record.model_dump(include=set(TURN_COLUMNS)),
        "injected_ids": json.dumps(record.injected_ids),
    }
    cursor = connection.execute(
        f"INSERT INTO turns ({', '.join(TURN_COLUMNS)}) "
        f"VALUES ({', '.join(':' + column for column in TURN_COLUMNS)})",
        turn,
    )
    verify(connection, "turns", ("turn_id",), [turn])
    connection.execute(
        "INSERT INTO turn_fts (rowid, text) VALUES (?, ?)", (cursor.lastrowid, record.text)
    )
    indexed = {"turn_id": record.turn_id, "embedding": vector.tobytes()}
    connection.execute(
        "INSERT INTO turn_vec (turn_id, embedding) VALUES (:turn_id, :embedding)", indexed
    )
    verify(connection, "turn_vec", ("turn_id",), [indexed])
    events = [
        {
            **correction.model_dump(include=set(EVENT_COLUMNS)),
            "event_id": new_id("E"),
            "turn_id": record.turn_id,
            "utterance_id": record.utterance_id,
            "ts": record.created_ts,
        }
        for correction in record.corrections
    ]
    connection.executemany(
        f"INSERT INTO lexicon_events ({', '.join(EVENT_COLUMNS)}) "
        f"VALUES ({', '.join(':' + column for column in EVENT_COLUMNS)})",
        events,
    )
    verify(connection, "lexicon_events", ("event_id",), events)
    attempts = [
        {"turn_id": record.turn_id, "type": humour_type, "ts": record.created_ts}
        for humour_type in record.humour_types
    ]
    connection.executemany(
        "INSERT INTO humour_attempts (turn_id, type, ts) VALUES (:turn_id, :type, :ts)", attempts
    )
    verify(connection, "humour_attempts", ("turn_id", "type"), attempts)
    return _turns(connection, "turn_id = :turn_id", {"turn_id": record.turn_id})[0]


def _correct_persons(connection: sqlite3.Connection, persons: dict[str, str]) -> int:
    rows = [
        {"turn_id": turn_id, "person_id": person_id} for turn_id, person_id in persons.items()
    ]
    cursor = connection.executemany(
        "UPDATE turns SET person_id = :person_id WHERE turn_id = :turn_id AND speaker = 'user'",
        rows,
    )
    user_turns = {
        row[0]
        for row in connection.execute(
            "SELECT turn_id FROM turns WHERE speaker = 'user' "
            "AND turn_id IN (SELECT value FROM json_each(?))",
            (json.dumps([row["turn_id"] for row in rows]),),
        )
    }
    verify(connection, "turns", ("turn_id",), [row for row in rows if row["turn_id"] in user_turns])
    return cursor.rowcount


def _turns(connection: sqlite3.Connection, where: str, parameters: dict) -> list[TurnRecord]:
    rows = connection.execute(f"SELECT * FROM turns WHERE {where}", parameters).fetchall()
    turn_ids = json.dumps([row["turn_id"] for row in rows])
    corrections: dict[str, list[dict]] = {}
    for event in connection.execute(
        "SELECT e.turn_id, e.raw_span, t.term, e.term_id, e.alias_id, e.method, e.cost, "
        "e.start_ts, e.end_ts FROM lexicon_events e LEFT JOIN lexicon_terms t "
        "ON t.term_id = e.term_id WHERE e.turn_id IN (SELECT value FROM json_each(?)) "
        "ORDER BY e.rowid",
        (turn_ids,),
    ):
        corrections.setdefault(event["turn_id"], []).append(dict(event))
    humour: dict[str, list[str]] = {}
    for attempt in connection.execute(
        "SELECT turn_id, type FROM humour_attempts "
        "WHERE turn_id IN (SELECT value FROM json_each(?)) ORDER BY rowid",
        (turn_ids,),
    ):
        humour.setdefault(attempt["turn_id"], []).append(attempt["type"])
    return [
        TurnRecord.model_validate(
            {
                **row,
                "injected_ids": json.loads(row["injected_ids"]),
                "corrections": corrections.get(row["turn_id"], []),
                "humour_types": humour.get(row["turn_id"], []),
            }
        )
        for row in rows
    ]
