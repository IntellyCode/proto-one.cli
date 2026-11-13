import json
import sqlite3

from jarvis.contracts import SpeakerCorrection
from jarvis.memory.database import Database
from jarvis.memory.read_back import verify

CORRECTION_COLUMNS = (
    "segment_id",
    "start_ts",
    "end_ts",
    "attributed_id",
    "corrected_id",
    "turn_id",
    "ts",
    "score",
    "embedding",
    "applied_ts",
)


class SpeakerCorrectionStore:
    """The `speaker_corrections` table: one correction per segment, its embedding held as JSON.

    A later correction of a segment replaces the earlier one. Every write reads back its rows
    before the commit.
    """

    def __init__(self, database: Database) -> None:
        self._database = database

    async def add(self, corrections: list[SpeakerCorrection]) -> None:
        """Stores `corrections`, replacing the stored correction of each segment.

        Raises:
            sqlite3.IntegrityError: The corrected person is absent from `persons`.
            LostWriteError: A stored row differs from its correction on read-back.
        """
        await self._database.run(lambda connection: _write(connection, corrections))

    async def pending(self) -> list[SpeakerCorrection]:
        """Returns the corrections `IdentityPass` has yet to apply, oldest first."""
        return await self._select("WHERE applied_ts IS NULL")

    async def corrections(self) -> list[SpeakerCorrection]:
        """Returns every stored correction, oldest first."""
        return await self._select("")

    async def applied(self, corrections: list[SpeakerCorrection], ts: float) -> None:
        """Marks `corrections` as applied at `ts`.

        Raises:
            LostWriteError: A stored row differs on read-back.
        """
        marked = [correction.model_copy(update={"applied_ts": ts}) for correction in corrections]
        await self._database.run(lambda connection: _write(connection, marked))

    async def _select(self, where: str) -> list[SpeakerCorrection]:
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT * FROM speaker_corrections {where} ORDER BY ts, segment_id"
            ).fetchall()
        )
        return [
            SpeakerCorrection.model_validate({**row, "embedding": json.loads(row["embedding"])})
            for row in rows
        ]


def _write(connection: sqlite3.Connection, corrections: list[SpeakerCorrection]) -> None:
    rows = [
        {**correction.model_dump(), "embedding": json.dumps(correction.embedding)}
        for correction in corrections
    ]
    connection.executemany(
        f"INSERT OR REPLACE INTO speaker_corrections ({', '.join(CORRECTION_COLUMNS)}) "
        f"VALUES ({', '.join(':' + column for column in CORRECTION_COLUMNS)})",
        rows,
    )
    verify(connection, "speaker_corrections", ("segment_id",), rows)
