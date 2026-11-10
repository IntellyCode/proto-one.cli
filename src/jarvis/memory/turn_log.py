import json
import sqlite3

import numpy as np

from jarvis.contracts import Channel, Speaker, TurnRecord
from jarvis.ids import new_id
from jarvis.memory.database import Database
from jarvis.memory.embedder import Embedder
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
    """

    def __init__(self, database: Database, embedder: Embedder):
        self._database = database
        self._embedder = embedder

    async def append(self, record: TurnRecord):
        """Stores `record` with its indexes, corrections and humour attempts in one transaction.

        Raises:
            LostWriteError: The stored turn, its embedding, a correction or a humour attempt
                differs from its row on read-back.
        """
        vector = (await self._embedder.documents([record.text]))[0]
        await self._database.run(lambda connection: _insert(connection, record, vector))

    async def get(self, turn_id: str) -> TurnRecord | None:
        """Returns the turn with `turn_id`, or None when it is absent."""
        turns = await self._select("turn_id = :turn_id", {"turn_id": turn_id})
        return turns[0] if turns else None

    async def conversation(self, conversation_id: str) -> list[TurnRecord]:
        """Returns the turns of one conversation in start order."""
        return await self._select(
            "conversation_id = :conversation_id ORDER BY t_start",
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
        self, ts: float, channel: Channel = "voice", speaker: Speaker = "user"
    ) -> list[TurnRecord]:
        """Returns the turns of `channel` and `speaker` that start after `ts`, in start order."""
        return await self._select(
            "t_start > :ts AND channel = :channel AND speaker = :speaker ORDER BY t_start",
            {"ts": ts, "channel": channel, "speaker": speaker},
        )

    async def last_user_turn(self) -> TurnRecord | None:
        """Returns the most recent turn spoken or typed by the user."""
        turns = await self._select("speaker = 'user' ORDER BY t_start DESC LIMIT 1", {})
        return turns[0] if turns else None

    async def _select(self, where: str, parameters: dict) -> list[TurnRecord]:
        return await self._database.run(lambda connection: _turns(connection, where, parameters))


def _insert(connection: sqlite3.Connection, record: TurnRecord, vector: np.ndarray):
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
