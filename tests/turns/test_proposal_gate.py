import pytest

from jarvis.turns.gate_context import GateContext
from jarvis.turns.proposal_gate import ProposalGate
from tests.turns.fakes import proposal

NOW = 1_000_000.0


def ctx(state="idle", delivered=frozenset()) -> GateContext:
    return GateContext(state=state, delivered_refs=set(delivered))


@pytest.mark.parametrize(
    ("source", "context", "outcome"),
    [
        ("session", ctx(), "accepted"),
        ("session", ctx(state="user_speaking"), "deferred"),
        ("session", ctx(state="answer_speaking"), "deferred"),
        ("session", ctx(state="user_thinking"), "deferred"),
        ("session", ctx(delivered={"S-1"}), "refused"),
        ("status", ctx(), "accepted"),
        ("status", ctx(state="user_paused"), "deferred"),
        ("intention", ctx(), "accepted"),
        ("intention", ctx(delivered={"S-1"}), "refused"),
    ],
)
def test_gate_table(source, context, outcome):
    assert ProposalGate().evaluate(proposal(source, 2, NOW), context) == outcome
