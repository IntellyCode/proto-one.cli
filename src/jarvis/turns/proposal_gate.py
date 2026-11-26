from jarvis.contracts import ProposalOutcome, SpeechProposal
from jarvis.turns.gate_context import GateContext


class ProposalGate:
    """The rule that decides whether a speech proposal is accepted, deferred or refused.

    A proposal whose source ref is in the delivery ledger is refused. Every other proposal is
    accepted the moment the turn state is `idle` and deferred in every other state.
    """

    def evaluate(self, proposal: SpeechProposal, ctx: GateContext) -> ProposalOutcome:
        """Returns the outcome of `proposal` in `ctx`."""
        if proposal.source_ref in ctx.delivered_refs:
            return "refused"
        return "accepted" if ctx.state == "idle" else "deferred"
