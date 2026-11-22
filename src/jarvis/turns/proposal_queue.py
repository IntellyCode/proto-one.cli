import time
from collections.abc import Callable
from typing import Literal

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import (
    FaceSourcePort,
    Injection,
    ProposalOutcome,
    ProposalResolved,
    SessionBridgeFault,
    SessionFinished,
    SignalLine,
    SpeechProposal,
    WorkerEvent,
    WorkerNotice,
)
from jarvis.ids import new_id
from jarvis.memory.proposal_store import ProposalStore
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.turns.gate_context import GateContext
from jarvis.turns.proposal_gate import ProposalGate
from jarvis.turns.riders import Rider, Riders
from jarvis.turns.turn_state_machine import TurnStateMachine

WORKER_EXPIRY_S = 1800.0
RIDING = ("worker", "intention", "status", "session")


class ProposalQueue:
    """Proactive-speech proposals through the gate, each carrying the injection System 1 receives.

    A new proposal is evaluated, stored and resolved; a deferred one waits in the queue. A retry
    re-evaluates the waiting proposals, higher priority first, and stops at the first accepted
    one. A waiting proposal expires at its `expires_ts`. A waiting question proposal also expires
    once `ended` names its question. Every resolution, delivery included, is published as
    `ProposalResolved`. The gate reads the turn state, the idle time, the latest human state, the
    quiet hours, the last proactive delivery and the delivered source refs.

    A deferred worker, intention, status or session proposal also rides with System 1's next
    query through `riders`, under its proposal id: once that query reached the session, the
    proposal leaves the queue as delivered; a query that failed first returns it to `riders`.
    Every resolution of a waiting proposal withdraws its rider. Question and heartbeat proposals
    wait for the gate alone. `hold_back` returns a proposal whose interjection was held before
    its query reached the session to the queue. Time for a riding delivery comes from `now`.
    """

    def __init__(
        self,
        config: HeartbeatConfig,
        bus: EventBus,
        proposals: ProposalStore,
        machine: TurnStateMachine,
        faces: FaceSourcePort | None,
        quiet_hours: Callable[[float], bool],
        riders: Riders,
        ended: Callable[[str], bool] = lambda source_ref: False,
        now: Callable[[], float] = time.time,
    ):
        self._riders = riders
        self._now = now
        self._gate = ProposalGate(config)
        self._bus = bus
        self._proposals = proposals
        self._machine = machine
        self._faces = faces
        self._quiet_hours = quiet_hours
        self._ended = ended
        self._pending: list[SpeechProposal] = []
        self._delivered: set[str] = set()
        self._last_proactive_ts: float | None = None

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
        """Resolves as expired every waiting proposal past its `expires_ts`.

        A waiting question proposal whose question `ended` names resolves as expired too.
        """
        for proposal in [
            p
            for p in self._pending
            if now >= p.expires_ts or (p.source == "question" and self._ended(p.source_ref))
        ]:
            self._pending.remove(proposal)
            self._riders.withdraw(proposal.proposal_id)
            self._resolve(proposal, "expired", now)

    def delivered(self, proposal: SpeechProposal, now: float):
        """Records `proposal` as spoken at `now` and resolves it as delivered."""
        self._riders.withdraw(proposal.proposal_id)
        self._delivered.add(proposal.source_ref)
        self._last_proactive_ts = now
        self._resolve(proposal, "delivered", now)

    def from_worker(self, event: WorkerEvent, now: float) -> SpeechProposal:
        """Returns the proposal for a done, waiting or failed worker event, expiring in 30 min.

        The injection is one `[Task]` line holding the summary, the evidence note, the worker's
        speech and detail whole, or its error. A done round is headed `finished "<summary>"`; a
        waiting round of a companion is headed `answered and stays with you "<summary>"` and
        holds the same lines. The proposal's source ref is the task id for the first round and
        `<task_id>#<round>` for a later one; the injection carries the task id.
        """
        if event.status == "done" or event.status == "waiting":
            head = "finished" if event.status == "done" else "answered and stays with you"
            text = "\n".join(
                part
                for part in (
                    f'{head} "{event.summary}"',
                    event.evidence_note if event.evidence_note else None,
                    event.speech if event.speech else None,
                    event.detail if event.detail else None,
                )
                if part
            )
        else:
            text = f'failed "{event.summary}": {event.error or ""}'
        return SpeechProposal(
            proposal_id=new_id("Q"),
            source="worker",
            source_ref=event.task_id if event.round == 1 else f"{event.task_id}#{event.round}",
            priority=event.priority,
            injection=Injection(
                kind="task",
                lines=[SignalRenderer().render([SignalLine(tag="Task", label=None, text=text)])],
                source_ref=event.task_id,
            ),
            evidence_ids=[],
            created_ts=now,
            expires_ts=now + WORKER_EXPIRY_S,
        )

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
            expires_ts=now + WORKER_EXPIRY_S,
        )

    def from_question(self, notice: WorkerNotice, now: float) -> SpeechProposal:
        """Returns the proposal for a worker's question, expiring in 30 min.

        An approval question of the gate is one `[Approval <action id>]` line holding the
        gate's text. Every other question is one `[Worker question]` line holding the task id,
        the core and the question. The proposal's source ref is the question id; the injection
        carries the task id.
        """
        if notice.action_id is not None:
            line = SignalLine(tag="Approval", label=notice.action_id, text=notice.text)
        else:
            text = f"{notice.task_id} ({notice.core}) waits on an answer: {notice.text}"
            line = SignalLine(tag="Worker question", label=None, text=text)
        return SpeechProposal(
            proposal_id=new_id("Q"),
            source="question",
            source_ref=notice.question_id,
            priority=3,
            injection=Injection(
                kind="question",
                lines=[SignalRenderer().render([line])],
                source_ref=notice.task_id,
            ),
            evidence_ids=[],
            created_ts=now,
            expires_ts=now + WORKER_EXPIRY_S,
        )

    def _wait(self, proposal: SpeechProposal):
        self._pending.append(proposal)
        if proposal.source in RIDING:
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
        state = self._machine.state
        return GateContext(
            state=state,
            idle_for_s=now - self._machine.idle_since if state == "idle" else 0.0,
            human=self._faces.latest_state() if self._faces is not None else None,
            now=now,
            last_proactive_ts=self._last_proactive_ts,
            quiet_hours=self._quiet_hours(now),
            delivered_refs=self._delivered,
        )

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
