from typing import Protocol

from jarvis.contracts.literals import ProposalOutcome
from jarvis.contracts.records.speech_proposal import SpeechProposal


class ProposalPort(Protocol):
    """The gate that decides whether a proposal is spoken."""

    async def propose_speech(self, proposal: SpeechProposal) -> ProposalOutcome:
        """Evaluates `proposal` and returns the gate's outcome."""
        ...
