import sqlite3
from contextlib import closing
from pathlib import Path

from tools.stored_turn import StoredTurn

COLUMNS = (
    "turn_id, conversation_id, speaker, channel, t_start, t_end, text, "
    "latency_to_first_audio_ms, bridge_source, bridge_text, created_ts"
)
TURNS = f"SELECT {COLUMNS} FROM turns ORDER BY created_ts, rowid"
ROLES = "SELECT role, COUNT(*) AS n FROM sdk_runs WHERE started_ts >= ? GROUP BY role"


class TurnReader:
    """Reads the turns and the finished SDK runs of one database."""

    def turns(self, path: Path) -> list[StoredTurn]:
        """Returns every stored turn, oldest first."""
        with closing(_connect(path)) as connection:
            rows = connection.execute(TURNS).fetchall()
        return [StoredTurn.model_validate(dict(row)) for row in rows]

    def count_assistants(self, path: Path) -> int:
        """Returns the number of assistant turns stored so far."""
        with closing(_connect(path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS n FROM turns WHERE speaker = 'assistant'"
            ).fetchone()
        return int(row["n"])

    def model_roles(self, path: Path, since: float) -> dict[str, int]:
        """Returns the number of finished SDK runs per role started at or after `since`."""
        with closing(_connect(path)) as connection:
            rows = connection.execute(ROLES, (since,)).fetchall()
        return {row["role"]: int(row["n"]) for row in rows}


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection
