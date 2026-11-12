from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import ProposalResolved, WorkerEvent
from jarvis.turns.proposal_queue import ProposalQueue
from jarvis.turns.turn_state_machine import TurnStateMachine
from tests.turns.fakes import FakeProposalStore, RecordingBus, proposal

HEARTBEAT = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").heartbeat
NOW = 1_000_000.0


def queue(quiet=False) -> tuple[ProposalQueue, TurnStateMachine, RecordingBus, FakeProposalStore]:
    bus, store = RecordingBus(), FakeProposalStore()
    machine = TurnStateMachine(bus, NOW, lambda: None)
    proposals = ProposalQueue(HEARTBEAT, bus, store, machine, None, lambda now: quiet)
    return proposals, machine, bus, store


def outcomes(bus: RecordingBus) -> list[str]:
    return [e.outcome for e in bus.of(ProposalResolved)]


async def test_deferred_proposal_is_accepted_by_a_later_idle_retry():
    proposals, machine, bus, store = queue()
    machine.enter("answer_speaking", NOW)
    worker = proposal("worker", 3, NOW)
    assert await proposals.propose(worker, NOW) == "deferred"
    assert proposals.retry(NOW + 1) is None
    machine.enter("idle", NOW + 1)
    assert proposals.retry(NOW + 1.5) is None
    assert proposals.retry(NOW + 2) is worker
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


async def test_a_delivered_ref_is_refused_after():
    proposals, _, bus, _ = queue()
    worker = proposal("worker", 3, NOW + 5)
    proposals.delivered(worker, NOW + 5)
    assert await proposals.propose(worker, NOW + 10) == "refused"
    assert outcomes(bus) == ["delivered", "refused"]


async def test_heartbeat_in_quiet_hours_is_refused():
    proposals, _, _, _ = queue(quiet=True)
    assert await proposals.propose(proposal("heartbeat", 1, NOW + 5), NOW + 5) == "refused"


def test_worker_events_become_proposals_with_a_30_min_expiry():
    proposals, *_ = queue()
    failed = WorkerEvent(
        ts=NOW,
        task_id="K-1",
        conversation_id=None,
        origin_turn_id=None,
        kind="answer",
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
