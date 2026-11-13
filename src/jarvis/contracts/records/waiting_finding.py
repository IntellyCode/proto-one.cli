from pydantic import BaseModel

from jarvis.contracts.literals import FindingSource


class WaitingFinding(BaseModel):
    """A finding held until its moment.

    A heartbeat finding or a background thought that waits until a conversation reaches its
    topic.
    """

    finding_id: str
    source: FindingSource
    source_ref: str
    text: str
    created_ts: float
    expires_ts: float
    surfaced_ts: float | None = None
    surfaced_conversation_id: str | None = None
