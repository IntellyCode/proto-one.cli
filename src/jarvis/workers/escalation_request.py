import hashlib

from pydantic import BaseModel, computed_field

from jarvis.contracts.literals import Effort, Role


class EscalationRequest(BaseModel):
    """One item a maintenance pass hands to Opus, with the evidence it rests on."""

    origin_role: Role
    origin_job_id: str
    question: str
    evidence: str
    effort: Effort = "high"

    @computed_field
    @property
    def escalation_id(self) -> str:
        """`K-` and the first 26 hex digits of the SHA-256 of origin role, job id and question."""
        key = f"{self.origin_role}\n{self.origin_job_id}\n{self.question}"
        return f"K-{hashlib.sha256(key.encode()).hexdigest()[:26]}"
