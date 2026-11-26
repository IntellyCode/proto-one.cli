import hashlib
import time
from collections.abc import Callable
from typing import Literal

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import (
    AgentAsked,
    AgentFinished,
    AgentStopped,
    Injection,
    ProposalOutcome,
    ProposalResolved,
    SessionBridgeFault,
    SessionFinished,
    SignalLine,
    SpeechProposal,
)
from jarvis.ids import new_id
from jarvis.memory.proposal_store import ProposalStore
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.turns.gate_context import GateContext
from jarvis.turns.proposal_gate import ProposalGate
from jarvis.turns.riders import Rider, Riders
from jarvis.turns.turn_state_machine import TurnStateMachine

EXPIRY_S = 1800.0
AGENT_EXPIRY_S = 86_400.0
AGENT_REF = "agent@"
QUESTION_REF = "agent-question@"
STOPPED_REF = "agent-stopped@"


class ProposalQueue:
    """Proactive-speech proposals through the gate, each carrying the injection System 1 receives.

    A new proposal is evaluated, stored and resolved; a deferred one waits in the queue. A retry
    re-evaluates the waiting proposals, higher priority first, and stops at the first accepted
    one. A waiting proposal expires at its `expires_ts`. Every resolution, delivery included, is
    published as `ProposalResolved`. The gate reads the turn state and the delivered source refs.

    A deferred proposal also rides with System 1's next query through `riders`, under its
    proposal id: once that query reached the session, the proposal leaves the queue as
    delivered; a query that failed first returns it to `riders`. Every resolution of a waiting
    proposal withdraws its rider. `hold_back` returns a proposal whose interjection was held before
    its query reached the session to the queue. Time for a riding delivery comes from `now`.
    """

    def __init__(
        self,
        bus: EventBus,
        proposals: ProposalStore,
        machine: TurnStateMachine,
        riders: Riders,
        now: Callable[[], float] = time.time,
    ):
        self._riders = riders
        self._now = now
        self._gate = ProposalGate()
        self._bus = bus
        self._proposals = proposals
        self._machine = machine
        self._pending: list[SpeechProposal] = []
        self._delivered: set[str] = set()

    async def load(self, since: float):
        """Loads the source refs delivered since `since` into the delivery ledger."""
        self._delivered = await self._proposals.delivered_refs(since)

    async def propose(self, proposal: SpeechProposal, now: float) -> ProposalOutcome:
        """Evaluates, stores and resolves `proposal`, keeping it when deferred."""
        outcome = self._gate.evaluate(proposal, self._context(now))
        logger.info("Proposal {} from {}: {}", proposal.proposal_id, proposal.source, outcome)
        await self._proposals.record(proposal, outcome)
        self._resolve(proposal, outcome, now)
        if outcome == "deferred":
            self._wait(proposal)
        return outcome

    def hold_back(self, proposal: SpeechProposal):
        """Returns `proposal`, whose interjection was held before it reached System 1, to wait."""
        logger.info("Proposal {} waits again", proposal.proposal_id)
        self._wait(proposal)

    def retry(self, now: float) -> SpeechProposal | None:
        """Resolves the waiting proposals the gate now decides; returns the first accepted one."""
        for proposal in sorted(self._pending, key=lambda p: (-p.priority, p.created_ts)):
            outcome = self._gate.evaluate(proposal, self._context(now))
            if outcome == "deferred":
                continue
            self._pending.remove(proposal)
            self._riders.withdraw(proposal.proposal_id)
            self._resolve(proposal, outcome, now)
            if outcome == "accepted":
                return proposal
        return None

    def expire(self, now: float):
        """Resolves as expired every waiting proposal past its `expires_ts`."""
        for proposal in [p for p in self._pending if now >= p.expires_ts]:
            self._pending.remove(proposal)
            self._riders.withdraw(proposal.proposal_id)
            self._resolve(proposal, "expired", now)

    def delivered(self, proposal: SpeechProposal, now: float):
        """Records `proposal` as spoken at `now` and resolves it as delivered."""
        self._riders.withdraw(proposal.proposal_id)
        self._delivered.add(proposal.source_ref)
        self._resolve(proposal, "delivered", now)

    def from_session(self, event: SessionFinished, now: float) -> SpeechProposal:
        """Returns the proposal for a finished session of the owner, expiring in 30 min.

        The injection is one `[Session <name>]` line: `replied (background work still running):
        <report>` for a reply, `finished all its work: <report>` for done, and `replied and
        finished all its work: <report>` for both; the proposal's source ref is the session id
        with the finish time.
        """
        line = SignalLine(tag="Session", label=event.name, text=event.text)
        return self._session_proposal(
            f"{event.session_id}@{event.ts}", SignalRenderer().render([line]), now
        )

    def from_agent_finished(self, event: AgentFinished, now: float) -> SpeechProposal:
        """Returns the proposal for a finished query of an agent, expiring in a day.

        The injection is one `[Agent <name>]` line carrying `finished: <report>`; the source ref
        names the agent and the report.
        """
        digest = hashlib.sha1(event.report.encode()).hexdigest()[:8]
        return self._agent_proposal(
            f"{AGENT_REF}{event.agent_id}:{digest}", event.name, f"finished: {event.report}", now
        )

    def from_agent_asked(self, event: AgentAsked, now: float) -> SpeechProposal:
        """Returns the proposal for a question an agent put through `escalate`, expiring in a day.

        The injection is one `[Agent <name>]` line carrying `asks <question>` with the question's
        id, its blocking flag and the default the agent continues on; the source ref names the
        agent and the question.
        """
        question = event.question
        text = (
            f"asks ({'blocking' if question.blocking else 'continues on its default meanwhile'}, "
            f"question id {question.question_id}, default: {question.default}): "
            f"{question.question}"
        )
        return self._agent_proposal(
            f"{QUESTION_REF}{event.agent_id}:{question.question_id}", event.name, text, now
        )

    def from_agent_stopped(self, event: AgentStopped, now: float) -> SpeechProposal:
        """Returns the proposal for an agent a restart stopped mid-work, expiring in a day.

        The injection is one `[Agent <name>]` line carrying `stopped by the restart while working
        on <task>; resume it with agent_resume or tell the owner`; the source ref names the agent
        and the time it was stopped.
        """
        text = (
            f"stopped by the restart while working on {event.task[:200]!r}; "
            "resume it with agent_resume or tell the owner"
        )
        return self._agent_proposal(
            f"{STOPPED_REF}{event.agent_id}:{event.stopped_ts:.0f}", event.name, text, now
        )

    def from_bridge_fault(self, event: SessionBridgeFault, now: float) -> SpeechProposal:
        """Returns the proposal for a session bridge fault, expiring in 30 min.

        The injection is one `[Status]` line that says the session bridge needs an update.
        """
        text = f"The session bridge needs an update: {event.reason}"
        line = SignalLine(tag="Status", label=None, text=text)
        return self._session_proposal(
            f"bridge@{event.reason}", SignalRenderer().render([line]), now
        )

    def _session_proposal(self, ref: str, line: str, now: float) -> SpeechProposal:
        return SpeechProposal(
            proposal_id=new_id("Q"),
            source="session",
            source_ref=ref,
            priority=2,
            injection=Injection(kind="session", lines=[line], source_ref=ref),
            evidence_ids=[],
            created_ts=now,
            expires_ts=now + EXPIRY_S,
        )

    def _agent_proposal(self, ref: str, name: str, text: str, now: float) -> SpeechProposal:
        line = SignalRenderer().render([SignalLine(tag="Agent", label=name, text=text)])
        return SpeechProposal(
            proposal_id=new_id("Q"),
            source="agent",
            source_ref=ref,
            priority=2,
            injection=Injection(kind="agent", lines=[line], source_ref=ref),
            evidence_ids=[],
            created_ts=now,
            expires_ts=now + AGENT_EXPIRY_S,
        )

    def _wait(self, proposal: SpeechProposal):
        self._pending.append(proposal)
        self._riders.offer(
            Rider(key=proposal.proposal_id, injection=proposal.injection),
            lambda: self._rode(proposal),
            lambda: None,
        )

    def _rode(self, proposal: SpeechProposal):
        """Resolves `proposal`, carried by a query that reached System 1, as delivered."""
        if proposal in self._pending:
            self._pending.remove(proposal)
        logger.info("Proposal {} rode with the turn", proposal.proposal_id)
        self.delivered(proposal, self._now())

    def _context(self, now: float) -> GateContext:
        return GateContext(state=self._machine.state, delivered_refs=self._delivered)

    def _resolve(
        self,
        proposal: SpeechProposal,
        outcome: ProposalOutcome | Literal["expired", "delivered"],
        now: float,
    ):
        self._bus.publish(
            ProposalResolved(
                ts=now,
                proposal_id=proposal.proposal_id,
                source_ref=proposal.source_ref,
                outcome=outcome,
            )
        )
