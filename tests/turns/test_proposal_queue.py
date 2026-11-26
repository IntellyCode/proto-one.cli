from jarvis.contracts import (
    ProposalResolved,
    SessionBridgeFault,
    SessionFinished,
    SubagentFinished,
)
from jarvis.turns.proposal_queue import ProposalQueue
from jarvis.turns.riders import Riders
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import FakeProposalStore, RecordingBus, proposal

NOW = 1_000_000.0


def queue() -> tuple[ProposalQueue, TurnStateMachine, RecordingBus, FakeProposalStore]:
    bus, store = RecordingBus(), FakeProposalStore()
    machine = TurnStateMachine(bus, NOW, lambda: None)
    proposals = ProposalQueue(bus, store, machine, Riders())
    return proposals, machine, bus, store


class LedgerStore(FakeProposalStore):
    """Proposal store whose delivered refs and load time the test sets."""

    def __init__(self, refs: set[str]):
        super().__init__()
        self.refs = refs
        self.since: float | None = None

    async def delivered_refs(self, since: float) -> set[str]:
        """Records `since` and returns the delivered refs."""
        self.since = since
        return set(self.refs)


def outcomes(bus: RecordingBus) -> list[str]:
    return [e.outcome for e in bus.of(ProposalResolved)]


async def test_deferred_proposal_is_accepted_by_a_later_idle_retry():
    proposals, machine, bus, store = queue()
    machine.enter("answer_speaking", NOW)
    made = proposal("session", 3, NOW)
    assert await proposals.propose(made, NOW) == "deferred"
    assert proposals.retry(NOW + 1) is None
    machine.enter("idle", NOW + 1)
    assert proposals.retry(NOW + 1) is made
    assert outcomes(bus) == ["deferred", "accepted"]
    assert store.records == [(made, "deferred")]
    assert proposals.retry(NOW + 3) is None


async def test_retry_takes_the_higher_priority_first():
    proposals, machine, _, _ = queue()
    machine.enter("answer_speaking", NOW)
    failure = proposal("session", 2, NOW, ref="S-2")
    result = proposal("session", 3, NOW + 0.5, ref="S-3")
    await proposals.propose(failure, NOW)
    await proposals.propose(result, NOW + 0.5)
    machine.enter("idle", NOW + 1)
    assert proposals.retry(NOW + 2) is result


async def test_waiting_proposal_expires():
    proposals, machine, bus, _ = queue()
    machine.enter("answer_speaking", NOW)
    await proposals.propose(proposal("session", 3, NOW), NOW)
    proposals.expire(NOW + 599)
    proposals.expire(NOW + 600)
    machine.enter("idle", NOW + 600)
    assert proposals.retry(NOW + 700) is None
    assert outcomes(bus) == ["deferred", "expired"]


async def test_a_delivered_ref_is_refused_after():
    proposals, _, bus, _ = queue()
    made = proposal("session", 3, NOW + 5)
    proposals.delivered(made, NOW + 5)
    assert await proposals.propose(made, NOW + 10) == "refused"
    assert outcomes(bus) == ["delivered", "refused"]


async def test_load_restores_the_delivered_refs():
    bus, store = RecordingBus(), LedgerStore({"S-1"})
    machine = TurnStateMachine(bus, NOW, lambda: None)
    proposals = ProposalQueue(bus, store, machine, Riders())
    await proposals.load(NOW - 7 * 86_400)
    assert store.since == NOW - 7 * 86_400
    assert await proposals.propose(proposal("session", 3, NOW), NOW + 1) == "refused"


async def test_a_finished_session_proposes_one_session_line_through_the_gate():
    proposals, _, bus, _ = queue()
    event = SessionFinished(
        ts=NOW, session_id="025775a3-aaaa", name="s1-60", cwd="/work", stage="both",
        report="Tests pass.",
    )
    proposal = proposals.from_session(event, NOW)
    await proposals.propose(proposal, NOW)
    assert (proposal.source, proposal.injection.kind) == ("session", "session")
    assert proposal.injection.lines == [
        "[Session s1-60]: replied and finished all its work: Tests pass."
    ]
    assert len(outcomes(bus)) == 1


def test_a_finished_subagent_proposes_one_status_line_under_its_ref():
    proposals, _, _, _ = queue()
    proposal = proposals.from_subagent(SubagentFinished(
        ts=0.0, task_id="t-1", status="completed", summary="Three PDFs.",
        source_ref="subagent@t-1", reply_waits=True,
    ), NOW)
    assert (proposal.source, proposal.source_ref) == ("status", "subagent@t-1")
    assert proposal.injection.source_ref == "subagent@t-1"
    assert proposal.injection.lines == [
        "[Status]: A background subagent finished (completed): Three PDFs."
    ]


def test_a_bridge_fault_proposes_one_status_line():
    proposals, _, _, _ = queue()
    proposal = proposals.from_bridge_fault(SessionBridgeFault(ts=NOW, reason="peerProtocol"), NOW)
    assert proposal.injection.lines == [
        "[Status]: The session bridge needs an update: peerProtocol"
    ]
