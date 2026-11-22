from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import (
    ProposalResolved,
    SessionBridgeFault,
    SessionFinished,
    WorkerEvent,
    WorkerNotice,
)
from jarvis.turns.proposal_queue import ProposalQueue
from jarvis.turns.riders import Riders
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import FakeProposalStore, RecordingBus, proposal

HEARTBEAT = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").heartbeat
NOW = 1_000_000.0


def queue(quiet=False) -> tuple[ProposalQueue, TurnStateMachine, RecordingBus, FakeProposalStore]:
    bus, store = RecordingBus(), FakeProposalStore()
    machine = TurnStateMachine(bus, NOW, lambda: None)
    proposals = ProposalQueue(HEARTBEAT, bus, store, machine, None, lambda now: quiet, Riders())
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


def worker_event(status: str = "done", **overrides) -> WorkerEvent:
    """Returns a worker event of K-1, with `overrides` applied."""
    event = WorkerEvent(
        ts=NOW,
        task_id="K-1",
        conversation_id=None,
        origin_turn_id=None,
        status=status,
        effort="low",
        summary="Find the plan",
        speech="Page four." if status in ("done", "waiting") else None,
        detail="Table 2." if status in ("done", "waiting") else None,
        sources=[],
        priority=3 if status in ("done", "waiting") else 2,
        cost_usd=None,
        error=None if status in ("done", "waiting") else "timeout",
    )
    return event.model_copy(update=overrides)


def outcomes(bus: RecordingBus) -> list[str]:
    return [e.outcome for e in bus.of(ProposalResolved)]


async def test_deferred_proposal_is_accepted_by_a_later_idle_retry():
    proposals, machine, bus, store = queue()
    machine.enter("answer_speaking", NOW)
    worker = proposal("worker", 3, NOW)
    assert await proposals.propose(worker, NOW) == "deferred"
    assert proposals.retry(NOW + 1) is None
    machine.enter("idle", NOW + 1)
    assert proposals.retry(NOW + 1) is worker
    assert outcomes(bus) == ["deferred", "accepted"]
    assert store.records == [(worker, "deferred")]
    assert proposals.retry(NOW + 3) is None


async def test_retry_takes_the_higher_priority_first():
    proposals, machine, _, _ = queue()
    machine.enter("answer_speaking", NOW)
    failure = proposal("worker", 2, NOW, ref="K-2")
    result = proposal("worker", 3, NOW + 0.5, ref="K-3")
    await proposals.propose(failure, NOW)
    await proposals.propose(result, NOW + 0.5)
    machine.enter("idle", NOW + 1)
    assert proposals.retry(NOW + 2) is result


async def test_waiting_proposal_expires():
    proposals, machine, bus, _ = queue()
    machine.enter("answer_speaking", NOW)
    await proposals.propose(proposal("worker", 3, NOW), NOW)
    proposals.expire(NOW + 599)
    proposals.expire(NOW + 600)
    machine.enter("idle", NOW + 600)
    assert proposals.retry(NOW + 700) is None
    assert outcomes(bus) == ["deferred", "expired"]


async def test_a_waiting_question_proposal_of_an_ended_question_expires():
    bus, store = RecordingBus(), FakeProposalStore()
    machine = TurnStateMachine(bus, NOW, lambda: None)
    ended: set[str] = set()
    proposals = ProposalQueue(
        HEARTBEAT, bus, store, machine, None, lambda now: False, Riders(), ended=ended.__contains__
    )
    machine.enter("answer_speaking", NOW)
    notice = WorkerNotice(
        ts=NOW,
        task_id="K-1",
        core="Core 1",
        kind="question",
        text="Alex's yes is needed for a step of K-1. Read back: «Send.»",
        question_id="Q-7",
        action_id="A-7",
    )
    await proposals.propose(proposals.from_question(notice, NOW), NOW)
    proposals.expire(NOW + 1)
    assert outcomes(bus) == ["deferred"]
    ended.add("Q-7")
    proposals.expire(NOW + 2)
    machine.enter("idle", NOW + 2)
    assert proposals.retry(NOW + 3) is None
    assert outcomes(bus) == ["deferred", "expired"]


async def test_a_worker_proposal_waits_whatever_ended_names():
    bus, store = RecordingBus(), FakeProposalStore()
    machine = TurnStateMachine(bus, NOW, lambda: None)
    proposals = ProposalQueue(
        HEARTBEAT, bus, store, machine, None, lambda now: False, Riders(), ended=lambda ref: True
    )
    machine.enter("answer_speaking", NOW)
    worker = proposal("worker", 3, NOW)
    await proposals.propose(worker, NOW)
    proposals.expire(NOW + 1)
    machine.enter("idle", NOW + 1)
    assert proposals.retry(NOW + 2) is worker


async def test_a_delivered_ref_is_refused_after():
    proposals, _, bus, _ = queue()
    worker = proposal("worker", 3, NOW + 5)
    proposals.delivered(worker, NOW + 5)
    assert await proposals.propose(worker, NOW + 10) == "refused"
    assert outcomes(bus) == ["delivered", "refused"]


async def test_heartbeat_in_quiet_hours_is_refused():
    proposals, _, _, _ = queue(quiet=True)
    assert await proposals.propose(proposal("heartbeat", 1, NOW + 5), NOW + 5) == "refused"


def test_a_second_round_has_its_own_delivery_key():
    proposals, *_ = queue()
    first = proposals.from_worker(worker_event(round=1), NOW)
    second = proposals.from_worker(worker_event(round=2), NOW)
    assert first.source_ref == "K-1"
    assert second.source_ref == "K-1#2"
    assert second.injection.source_ref == "K-1"


def test_the_evidence_note_is_its_own_line_after_the_summary():
    proposals, *_ = queue()
    made = proposals.from_worker(
        worker_event(evidence_note="3 of 4 quotes found in their files"), NOW
    )
    assert made.injection.lines == [
        '[Task]: finished "Find the plan"\n'
        "3 of 4 quotes found in their files\n"
        "Page four.\nTable 2."
    ]


def test_a_waiting_round_is_headed_as_answered_and_stays_with_you():
    proposals, *_ = queue()
    made = proposals.from_worker(worker_event(status="waiting"), NOW)
    assert made.injection.lines == [
        '[Task]: answered and stays with you "Find the plan"\nPage four.\nTable 2.'
    ]


def test_a_worker_question_becomes_a_question_proposal():
    proposals, *_ = queue()
    notice = WorkerNotice(
        ts=NOW,
        task_id="K-1",
        core="Core 1",
        kind="question",
        text="Which file?",
        question_id="Q-7",
    )
    made = proposals.from_question(notice, NOW)
    assert (made.source, made.source_ref, made.priority) == ("question", "Q-7", 3)
    assert made.injection.kind == "question"
    assert made.injection.source_ref == "K-1"
    assert made.injection.lines == [
        "[Worker question]: K-1 (Core 1) waits on an answer: Which file?"
    ]
    assert made.expires_ts == NOW + 1800


def test_an_approval_question_renders_under_its_own_tag():
    proposals, *_ = queue()
    notice = WorkerNotice(
        ts=NOW,
        task_id="K-1",
        core="Core 1",
        kind="question",
        text="Alex's yes is needed for a step of K-1. Read back: «Send.»",
        question_id="Q-7",
        action_id="A-7",
    )
    made = proposals.from_question(notice, NOW)
    assert made.injection.lines == [
        "[Approval A-7]: Alex's yes is needed for a step of K-1. Read back: «Send.»"
    ]
    assert made.source_ref == "Q-7"


async def test_load_restores_the_delivered_refs():
    bus, store = RecordingBus(), LedgerStore({"K-1"})
    machine = TurnStateMachine(bus, NOW, lambda: None)
    proposals = ProposalQueue(HEARTBEAT, bus, store, machine, None, lambda now: False, Riders())
    await proposals.load(NOW - 7 * 86_400)
    assert store.since == NOW - 7 * 86_400
    assert await proposals.propose(proposal("worker", 3, NOW), NOW + 1) == "refused"


def test_worker_events_become_proposals_with_a_30_min_expiry():
    proposals, *_ = queue()
    failed = WorkerEvent(
        ts=NOW,
        task_id="K-1",
        conversation_id=None,
        origin_turn_id=None,
        status="failed",
        effort="low",
        summary="Find the plan",
        speech=None,
        detail=None,
        sources=[],
        priority=2,
        cost_usd=None,
        error="timeout",
    )
    made = proposals.from_worker(failed, NOW)
    assert (made.source, made.source_ref, made.priority) == ("worker", "K-1", 2)
    assert made.injection.kind == "task"
    assert made.injection.source_ref == "K-1"
    assert made.injection.lines == ['[Task]: failed "Find the plan": timeout']
    assert made.expires_ts == NOW + 1800
    done = failed.model_copy(
        update={"status": "done", "speech": "Page four.", "detail": "Table 2.", "error": None}
    )
    told = proposals.from_worker(done, NOW)
    assert told.injection.lines == ['[Task]: finished "Find the plan"\nPage four.\nTable 2.']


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


def test_a_bridge_fault_proposes_one_status_line():
    proposals, _, _, _ = queue()
    proposal = proposals.from_bridge_fault(SessionBridgeFault(ts=NOW, reason="peerProtocol"), NOW)
    assert proposal.injection.lines == [
        "[Status]: The session bridge needs an update: peerProtocol"
    ]
