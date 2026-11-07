from typing import Literal

from jarvis.contracts.events.event import Event
from jarvis.contracts.literals import ProposalOutcome


class ProposalResolved(Event):
    """The resolution of a speech proposal."""

    proposal_id: str
    source_ref: str
    outcome: ProposalOutcome | Literal["expired", "delivered"]
