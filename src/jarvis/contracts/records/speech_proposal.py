from typing import Literal, Self

from pydantic import BaseModel, model_validator

from jarvis.contracts.literals import ProposalSource


class SpeechProposal(BaseModel):
    """A request to speak unprompted, decided by the proposal gate.

    Exactly one of `instruction` (phrased by the responder) and `text` (spoken verbatim) is set.
    `source_ref` is the task id or heartbeat tick id and keys the delivery ledger.
    """

    proposal_id: str
    source: ProposalSource
    source_ref: str
    priority: Literal[1, 2, 3]
    instruction: str | None
    text: str | None
    evidence_ids: list[str]
    created_ts: float
    expires_ts: float

    @model_validator(mode="after")
    def _one_of_instruction_or_text(self) -> Self:
        if (self.instruction is None) == (self.text is None):
            raise ValueError("exactly one of instruction and text is set")
        return self
