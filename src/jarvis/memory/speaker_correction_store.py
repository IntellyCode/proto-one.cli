import json

from pydantic import BaseModel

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


class SpeakerCorrection(BaseModel):
    """A person's correction of who spoke one speech segment.

    `start_ts` and `end_ts` are the segment's wall-clock span, `attributed_id` the person the
    label named (None for a temporary guest) and `corrected_id` the person who spoke. `score` is
    the label's score, None for the `assumed` band, and `embedding` the segment's unit speaker
    embedding. `applied_ts` is when `IdentityPass` moved the segment, None until then.
    """

    segment_id: str
    start_ts: float
    end_ts: float
    attributed_id: str | None
    corrected_id: str
    turn_id: str
    ts: float
    score: float | None
    embedding: list[float]
    applied_ts: float | None


class SpeakerCorrectionStore:
    """The `speaker_corrections` table: one correction per segment, its embedding held as JSON.

    A later correction of a segment replaces the earlier one. Every write reads back its rows
    before the commit.
    """

    def __init__(self, database: Database):
        self._database = database

    async def add(self, corrections: list[SpeakerCorrection]):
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

    async def applied(self, corrections: list[SpeakerCorrection], ts: float):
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


def _write(connection, corrections: list[SpeakerCorrection]):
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
