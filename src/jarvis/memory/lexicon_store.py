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
        await self._database.run(lambda connection: _upsert(connection, term.model_dump()))


def _upsert(connection: sqlite3.Connection, values: dict) -> None:
    updates = ", ".join(f"{column} = excluded.{column}" for column in TERM_COLUMNS[1:])
    connection.execute(
        f"INSERT INTO lexicon_terms ({', '.join(TERM_COLUMNS)}) "
        f"VALUES ({', '.join(':' + column for column in TERM_COLUMNS)}) "
        f"ON CONFLICT (term_id) DO UPDATE SET {updates}",
        values,
    )
    verify(connection, "lexicon_terms", ("term_id",), [{c: values[c] for c in TERM_COLUMNS}])
