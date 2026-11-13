import json
import sqlite3

from jarvis.contracts import VoiceProfile
from jarvis.memory.database import Database
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.read_back import verify

PROFILE_COLUMNS = ("person_id", "centroid", "embeddings", "n_updates", "updated_ts")


class VoiceProfileStore:
    """The `voice_profiles` table: one stored voice per person, its vectors held as JSON.

    Every write reads back its row before the commit.
    """

    def __init__(self, database: Database) -> None:
        self._database = database

    async def put(self, profile: VoiceProfile) -> None:
        """Stores `profile`, replacing the stored profile of its person.

        Raises:
            sqlite3.IntegrityError: The profile's person is absent from `persons`.
            LostWriteError: The stored row differs from `profile` on read-back.
        """
        row = {
            **profile.model_dump(),
            "centroid": json.dumps(profile.centroid),
            "embeddings": json.dumps(profile.embeddings),
        }

        def write(connection: sqlite3.Connection) -> None:
            connection.execute(
                f"INSERT OR REPLACE INTO voice_profiles ({', '.join(PROFILE_COLUMNS)}) "
                f"VALUES ({', '.join(':' + column for column in PROFILE_COLUMNS)})",
                row,
            )
            verify(connection, "voice_profiles", ("person_id",), [row])

        await self._database.run(write)

    async def get(self, person_id: str) -> VoiceProfile | None:
        """Returns the profile of `person_id`, or None when it has none."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM voice_profiles WHERE person_id = ?", (person_id,)
            ).fetchone()
        )
        return None if row is None else _profile(row)

    async def profiles(self) -> list[VoiceProfile]:
        """Returns every stored profile."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM voice_profiles ORDER BY person_id"
            ).fetchall()
        )
        return [_profile(row) for row in rows]

    async def delete(self, person_id: str) -> None:
        """Deletes the profile of `person_id`.

        Raises:
            LostWriteError: The profile remains on read-back.
        """

        def write(connection: sqlite3.Connection) -> None:
            connection.execute("DELETE FROM voice_profiles WHERE person_id = ?", (person_id,))
            if connection.execute(
                "SELECT 1 FROM voice_profiles WHERE person_id = ?", (person_id,)
            ).fetchone():
                raise LostWriteError("voice_profiles", [person_id])

        await self._database.run(write)


def _profile(row: sqlite3.Row) -> VoiceProfile:
    return VoiceProfile.model_validate(
        {
            **row,
            "centroid": json.loads(row["centroid"]),
            "embeddings": json.loads(row["embeddings"]),
        }
    )
