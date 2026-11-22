from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.gate_context import GateContext
from jarvis.turns.proposal_gate import ProposalGate
from tests.turns.fakes import human, proposal

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").heartbeat
NOW = 1_000_000.0
PRESENT = human()


def ctx(
    state="idle",
    idle_for_s=5.0,
    who=PRESENT,
    last_proactive_ts=None,
    quiet_hours=False,
    delivered=frozenset(),
) -> GateContext:
    return GateContext(
        state=state,
        idle_for_s=idle_for_s,
        human=who,
        now=NOW,
        last_proactive_ts=last_proactive_ts,
        quiet_hours=quiet_hours,
        delivered_refs=set(delivered),
    )


@pytest.mark.parametrize(
    ("source", "priority", "context", "outcome"),
    [
        ("worker", 3, ctx(idle_for_s=0.0), "accepted"),
        ("worker", 3, ctx(state="user_speaking"), "deferred"),
        ("worker", 3, ctx(state="answer_speaking"), "deferred"),
        ("worker", 3, ctx(who=human(present=False)), "deferred"),
        ("worker", 3, ctx(who=None), "accepted"),
        ("worker", 3, ctx(delivered={"K-1"}), "refused"),
        ("worker", 2, ctx(idle_for_s=1.0), "accepted"),
        ("worker", 2, ctx(state="user_speaking"), "deferred"),
        ("worker", 2, ctx(who=human(present=False)), "accepted"),
        ("worker", 2, ctx(delivered={"K-1"}), "refused"),
        ("heartbeat", 1, ctx(idle_for_s=3.0), "accepted"),
        ("heartbeat", 1, ctx(who=None), "accepted"),
        ("heartbeat", 1, ctx(idle_for_s=2.0), "deferred"),
        ("heartbeat", 1, ctx(state="user_thinking"), "deferred"),
        ("heartbeat", 1, ctx(who=human(activity="typing")), "deferred"),
        ("heartbeat", 1, ctx(who=human(activity="on_phone")), "deferred"),
        ("heartbeat", 1, ctx(last_proactive_ts=NOW - 30 * 60), "deferred"),
        ("heartbeat", 1, ctx(last_proactive_ts=NOW - 91 * 60), "accepted"),
        ("heartbeat", 1, ctx(who=human(present=False)), "refused"),
        ("heartbeat", 1, ctx(quiet_hours=True), "refused"),
        ("heartbeat", 1, ctx(delivered={"K-1"}), "refused"),
    ],
)
def test_gate_table(source, priority, context, outcome):
    assert ProposalGate(CONFIG).evaluate(proposal(source, priority, NOW), context) == outcome


def test_an_intention_follows_the_worker_rule():
    gate = ProposalGate(CONFIG)
    assert gate.evaluate(proposal("intention", 2, NOW), ctx(idle_for_s=0.0)) == "accepted"
    assert gate.evaluate(proposal("intention", 2, NOW), ctx(state="user_paused")) == "deferred"


def test_a_question_follows_the_worker_rule():
    gate = ProposalGate(CONFIG)
    assert gate.evaluate(proposal("question", 2, NOW), ctx(idle_for_s=1.0)) == "accepted"
    assert (
        gate.evaluate(proposal("question", 2, NOW), ctx(state="answer_speaking")) == "deferred"
    )
