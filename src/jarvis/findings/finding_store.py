import numpy as np

from jarvis.contracts import WaitingFinding
from jarvis.memory.database import Database


class FindingStore:
    """The `waiting_findings` table: findings that wait for their moment, with their vectors."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def add(self, finding: WaitingFinding, vector: np.ndarray) -> None:
        """Stores `finding` with its embedding."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO waiting_findings (finding_id, source, source_ref, text, vector, "
                "created_ts, expires_ts, surfaced_ts, surfaced_conversation_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    finding.finding_id,
                    finding.source,
                    finding.source_ref,
                    finding.text,
                    vector.astype(np.float32).tobytes(),
                    finding.created_ts,
                    finding.expires_ts,
                    finding.surfaced_ts,
                    finding.surfaced_conversation_id,
                ),
            )
        )

    async def open(self, now: float) -> list[tuple[WaitingFinding, np.ndarray]]:
        """Returns the unsurfaced, unexpired findings with their vectors, oldest first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM waiting_findings "
                "WHERE surfaced_ts IS NULL AND expires_ts > ? ORDER BY created_ts",
                (now,),
            ).fetchall()
        )
        return [
            (WaitingFinding.model_validate({**row}), _vector(row["vector"])) for row in rows
        ]

    async def surface(self, ids: list[str], now: float, conversation_id: str | None) -> None:
        """Stamps the findings `ids` as surfaced at `now` in the conversation."""
        await self._database.run(
            lambda connection: connection.executemany(
                "UPDATE waiting_findings SET surfaced_ts = ?, surfaced_conversation_id = ? "
                "WHERE finding_id = ?",
                [(now, conversation_id, finding_id) for finding_id in ids],
            )
        )


def _vector(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)
