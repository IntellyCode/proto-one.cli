import json
import sqlite3

from jarvis.contracts import PrincipleRevision
from jarvis.memory.database import Database


class RevisionLog:
    """The `principle_revisions` table: the versioned history of every principle."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def append(self, revision: PrincipleRevision) -> None:
        """Stores `revision`."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO principle_revisions (rev_id, principle_id, version, op, author, "
                "model, effort, reason, old_text, new_text, old_attrs, new_attrs, parent_ids, "
                "observation_ids, ts, run_id) VALUES (:rev_id, :principle_id, :version, :op, "
                ":author, :model, :effort, :reason, :old_text, :new_text, :old_attrs, :new_attrs, "
                ":parent_ids, :observation_ids, :ts, :run_id)",
                {
                    **revision.model_dump(),
                    "old_attrs": _dumps(revision.old_attrs),
                    "new_attrs": _dumps(revision.new_attrs),
                    "parent_ids": json.dumps(revision.parent_ids),
                    "observation_ids": json.dumps(revision.observation_ids),
                },
            )
        )

    async def history(self, principle_id: str) -> list[PrincipleRevision]:
        """Returns the revisions of one principle in version order."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM principle_revisions WHERE principle_id = ? ORDER BY version",
                (principle_id,),
            ).fetchall()
        )
        return [_revision(row) for row in rows]


def _dumps(attrs: dict | None) -> str | None:
    return None if attrs is None else json.dumps(attrs)


def _revision(row: sqlite3.Row) -> PrincipleRevision:
    return PrincipleRevision.model_validate(
        {
            **row,
            "old_attrs": None if row["old_attrs"] is None else json.loads(row["old_attrs"]),
            "new_attrs": None if row["new_attrs"] is None else json.loads(row["new_attrs"]),
            "parent_ids": json.loads(row["parent_ids"]),
            "observation_ids": json.loads(row["observation_ids"]),
        }
    )
