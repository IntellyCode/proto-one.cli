from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.literals import ProposalSource
from jarvis.contracts.records.injection import Injection


class SpeechProposal(BaseModel):
    """A request to speak unprompted, decided by the proposal gate.

    `injection` holds the signal lines System 1 receives when the proposal is accepted.
    `source_ref` is the task id or heartbeat tick id and keys the delivery ledger.
    """

    proposal_id: str
    source: ProposalSource
    source_ref: str
    priority: Literal[1, 2, 3]
    injection: Injection
    evidence_ids: list[str]
    created_ts: float
    expires_ts: float
