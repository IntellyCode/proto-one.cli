import json
import sqlite3

from jarvis.contracts import AliasState, LexiconAlias, LexiconState, LexiconTerm
from jarvis.memory.database import Database
from jarvis.memory.read_back import verify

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
    """The lexicon tables: canonical terms and their aliases."""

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
