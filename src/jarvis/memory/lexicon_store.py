import json
import sqlite3

from jarvis.contracts import AliasState, LexiconAlias, LexiconRevision, LexiconState, LexiconTerm
from jarvis.memory.database import Database
from jarvis.memory.read_back import require, verify

TERM_COLUMNS = (
    "term_id",
    "person_id",
    "term",
    "kind",
    "source",
    "state",
    "hits",
    "created_ts",
    "last_seen_ts",
)

ALIAS_COLUMNS = (
    "alias_id",
    "term_id",
    "person_id",
    "alias",
    "state",
    "confidence",
    "evidence",
    "n_conversations",
    "hits",
    "undone",
    "created_ts",
    "accepted_ts",
    "retired_ts",
    "retired_reason",
)


class LexiconStore:
    """The lexicon tables: canonical terms, their aliases, applied corrections and curation."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def terms(self, person_id: str, states: list[LexiconState]) -> list[LexiconTerm]:
        """Returns the terms of `person_id` in `states`, in alphabetical order."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM lexicon_terms WHERE person_id = ? "
                "AND state IN (SELECT value FROM json_each(?)) ORDER BY term",
                (person_id, json.dumps(states)),
            ).fetchall()
        )
        return [LexiconTerm.model_validate(dict(row)) for row in rows]

    async def aliases(self, person_id: str, states: list[AliasState]) -> list[LexiconAlias]:
        """Returns the aliases of `person_id` in `states`, in alphabetical order."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM lexicon_aliases WHERE person_id = ? "
                "AND state IN (SELECT value FROM json_each(?)) ORDER BY alias",
                (person_id, json.dumps(states)),
            ).fetchall()
        )
        return [
            LexiconAlias.model_validate({**row, "evidence": json.loads(row["evidence"])})
            for row in rows
        ]

    async def upsert_term(self, term: LexiconTerm) -> None:
        """Stores `term`, replacing every field of the stored term with the same `term_id`.

        Raises:
            LostWriteError: The stored term differs from `term` on read-back.
        """
        await self._database.run(
            lambda connection: _upsert(connection, "lexicon_terms", TERM_COLUMNS, term.model_dump())
        )

    async def upsert_alias(self, alias: LexiconAlias) -> None:
        """Stores `alias`, replacing every field of the stored alias with the same `alias_id`.

        Raises:
            LostWriteError: The stored alias differs from `alias` on read-back.
        """
        await self._database.run(
            lambda connection: _upsert(
                connection,
                "lexicon_aliases",
                ALIAS_COLUMNS,
                {**alias.model_dump(), "evidence": json.dumps(alias.evidence)},
            )
        )

    async def append_revision(self, revision: LexiconRevision) -> None:
        """Stores `revision` in the curation history.

        Raises:
            LostWriteError: The stored revision differs from `revision` on read-back.
        """
        await self._database.run(
            lambda connection: _append_revision(
                connection, {**revision.model_dump(), "evidence": json.dumps(revision.evidence)}
            )
        )

    async def record_hits(self, term_ids: list[str], alias_ids: list[str], ts: float) -> None:
        """Counts one hit on each term and alias, and stamps each term as last seen at `ts`.

        Raises:
            ValueError: A term or alias of `term_ids` or `alias_ids` is absent.
            LostWriteError: A counted row holds another count or timestamp on read-back.
        """
        await self._database.run(lambda connection: _hits(connection, term_ids, alias_ids, ts))

    async def mark_undone(self, event_ids: list[str]) -> None:
        """Sets the outcome of the applied corrections with `event_ids` to `undone`.

        Raises:
            ValueError: A correction of `event_ids` is absent.
            LostWriteError: A marked correction holds another outcome on read-back.
        """
        await self._database.run(lambda connection: _undo(connection, event_ids))

    async def forget_person(self, person_id: str) -> int:
        """Deletes every lexicon row of `person_id` and returns the number of rows deleted."""
        return await self._database.run(lambda connection: _forget_person(connection, person_id))


def _upsert(
    connection: sqlite3.Connection, table: str, columns: tuple[str, ...], values: dict
) -> None:
    key = columns[0]
    updates = ", ".join(f"{column} = excluded.{column}" for column in columns[1:])
    connection.execute(
        f"INSERT INTO {table} ({', '.join(columns)}) "
        f"VALUES ({', '.join(':' + column for column in columns)}) "
        f"ON CONFLICT ({key}) DO UPDATE SET {updates}",
        values,
    )
    verify(connection, table, (key,), [{column: values[column] for column in columns}])


def _append_revision(connection: sqlite3.Connection, values: dict) -> None:
    connection.execute(
        "INSERT INTO lexicon_revisions (rev_id, person_id, target_id, op, author, model, "
        "reason, evidence, confidence, run_id, ts) VALUES (:rev_id, :person_id, "
        ":target_id, :op, :author, :model, :reason, :evidence, :confidence, :run_id, :ts)",
        values,
    )
    verify(connection, "lexicon_revisions", ("rev_id",), [values])


def _hits(
    connection: sqlite3.Connection, term_ids: list[str], alias_ids: list[str], ts: float
) -> None:
    terms = require(connection, "lexicon_terms", "term_id", term_ids)
    aliases = require(connection, "lexicon_aliases", "alias_id", alias_ids)
    connection.execute(
        "UPDATE lexicon_terms SET hits = hits + 1, last_seen_ts = ? "
        "WHERE term_id IN (SELECT value FROM json_each(?))",
        (ts, json.dumps(term_ids)),
    )
    connection.execute(
        "UPDATE lexicon_aliases SET hits = hits + 1 "
        "WHERE alias_id IN (SELECT value FROM json_each(?))",
        (json.dumps(alias_ids),),
    )
    verify(
        connection,
        "lexicon_terms",
        ("term_id",),
        [{"term_id": row["term_id"], "hits": row["hits"] + 1, "last_seen_ts": ts} for row in terms],
    )
    verify(
        connection,
        "lexicon_aliases",
        ("alias_id",),
        [{"alias_id": row["alias_id"], "hits": row["hits"] + 1} for row in aliases],
    )


def _forget_person(connection: sqlite3.Connection, person_id: str) -> int:
    deleted = 0
    for table in ("lexicon_aliases", "lexicon_terms", "lexicon_events", "lexicon_revisions"):
        cursor = connection.execute(f"DELETE FROM {table} WHERE person_id = ?", (person_id,))
        deleted += cursor.rowcount
    return deleted


def _undo(connection: sqlite3.Connection, event_ids: list[str]) -> None:
    require(connection, "lexicon_events", "event_id", event_ids)
    connection.execute(
        "UPDATE lexicon_events SET outcome = 'undone' "
        "WHERE event_id IN (SELECT value FROM json_each(?))",
        (json.dumps(event_ids),),
    )
    verify(
        connection,
        "lexicon_events",
        ("event_id",),
        [{"event_id": event_id, "outcome": "undone"} for event_id in event_ids],
    )


