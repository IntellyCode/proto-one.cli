import json
import sqlite3
import time
from typing import Literal

from jarvis.contracts import ProposalOutcome, ProposalResolved, SpeechProposal
from jarvis.memory.database import Database


class ProposalStore:
    """The `proposals` table: every speech proposal with its latest outcome.

    The proposal's injection is stored as JSON in the `instruction` column.
    """

    def __init__(self, database: Database) -> None:
        self._database = database

    async def record(
        self, proposal: SpeechProposal, outcome: ProposalOutcome | Literal["expired", "delivered"]
    ) -> None:
        """Stores `proposal` with `outcome`, replacing the stored proposal with the same id."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT OR REPLACE INTO proposals (proposal_id, source, source_ref, priority, "
                "instruction, evidence_ids, created_ts, expires_ts, outcome, resolved_ts) "
                "VALUES (:proposal_id, :source, :source_ref, :priority, :instruction, "
                ":evidence_ids, :created_ts, :expires_ts, :outcome, :resolved_ts)",
                {
                    **proposal.model_dump(exclude={"injection"}),
                    "instruction": proposal.injection.model_dump_json(),
                    "evidence_ids": json.dumps(proposal.evidence_ids),
                    "outcome": outcome,
                    "resolved_ts": time.time(),
                },
            )
        )

    async def resolve(self, event: ProposalResolved) -> None:
        """Sets the outcome and resolution time of the stored proposal named by `event`."""
        await self._database.run(
            lambda connection: connection.execute(
                "UPDATE proposals SET outcome = ?, resolved_ts = ? WHERE proposal_id = ?",
                (event.outcome, event.ts, event.proposal_id),
            )
        )

    async def delivered_refs(self, since: float) -> set[str]:
        """Returns the source refs of the proposals delivered at or after `since`."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT source_ref FROM proposals WHERE outcome = 'delivered' AND resolved_ts >= ?",
                (since,),
            ).fetchall()
        )
        return {row["source_ref"] for row in rows}

    async def pending(self) -> list[SpeechProposal]:
        """Returns the deferred and expired proposals of undelivered source refs, oldest first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM proposals WHERE outcome IN ('deferred', 'expired') AND source_ref "
                "NOT IN (SELECT source_ref FROM proposals WHERE outcome = 'delivered') "
                "ORDER BY created_ts"
            ).fetchall()
        )
        return [_proposal(row) for row in rows]


def _proposal(row: sqlite3.Row) -> SpeechProposal:
    return SpeechProposal.model_validate(
        {
            **row,
            "injection": json.loads(row["instruction"]),
            "evidence_ids": json.loads(row["evidence_ids"]),
        }
    )
