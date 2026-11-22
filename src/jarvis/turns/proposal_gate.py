from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import ProposalOutcome, SpeechProposal
from jarvis.turns.gate_context import GateContext

HEARTBEAT_IDLE_S = 3.0
BUSY = {"typing", "on_phone"}


class ProposalGate:
    """The rules that decide whether a speech proposal is accepted, deferred or refused.

    A proposal whose source ref is in the delivery ledger is refused. Presence counts as true
    without a human state. A worker, intention, question, status or session proposal is accepted
    the moment the turn state is `idle` and deferred in every other state; one at priority 3 is
    also deferred while the owner is absent. A heartbeat proposal is Jarvis's own initiative and
    waits for a lull: it is refused while the owner is absent and during quiet hours, is deferred
    while they type or are on the phone, before 3 s of idle, and within `proactive_cooldown_min`
    of the last proactive speech, and is accepted in every other case.
    """

    def __init__(self, config: HeartbeatConfig):
        self._cooldown_s = config.proactive_cooldown_min * 60

    def evaluate(self, proposal: SpeechProposal, ctx: GateContext) -> ProposalOutcome:
        """Returns the outcome of `proposal` in `ctx`."""
        if proposal.source_ref in ctx.delivered_refs:
            return "refused"
        present = ctx.human is None or ctx.human.present
        idle_s = ctx.idle_for_s if ctx.state == "idle" else 0.0
        if proposal.source == "heartbeat":
            if not present or ctx.quiet_hours:
                return "refused"
            busy = ctx.human is not None and ctx.human.activity in BUSY
            cooling = (
                ctx.last_proactive_ts is not None
                and ctx.now - ctx.last_proactive_ts < self._cooldown_s
            )
            if busy or cooling or idle_s < HEARTBEAT_IDLE_S:
                return "deferred"
            return "accepted"
        if proposal.priority == 3 and not present:
            return "deferred"
        return "accepted" if ctx.state == "idle" else "deferred"
