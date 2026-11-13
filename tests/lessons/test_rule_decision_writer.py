import pytest

from jarvis.lessons.rule_decision import RuleDecision
from jarvis.lessons.rule_decision_writer import RuleDecisionWriter
from tests.contracts.samples import MEMORY

FIRST = MEMORY.model_copy(update={"id": "M-1"})
SECOND = MEMORY.model_copy(update={"id": "M-2"})


class RecordingWriter(RuleDecisionWriter):
    """Records which method `write` calls, with the decision's op and the rules it passes."""

    def __init__(self):
        super().__init__(None)
        self.calls = []

    async def reword(self, scope, decision, rule, now, job_id):
        """Records a reword call."""
        self.calls.append(("reword", decision.op, [rule.id]))

    async def merge(self, scope, decision, rules, now, job_id):
        """Records a merge call."""
        self.calls.append(("merge", decision.op, [rule.id for rule in rules]))

    async def split(self, scope, decision, rule, now, job_id):
        """Records a split call."""
        self.calls.append(("split", decision.op, [rule.id]))

    async def retire(self, scope, decision, rule, now, job_id):
        """Records a retire call."""
        self.calls.append(("retire", decision.op, [rule.id]))


@pytest.mark.parametrize(
    ("op", "rule_ids", "method"),
    [
        ("reword", ["M-1"], "reword"),
        ("add_example", ["M-1"], "reword"),
        ("merge", ["M-1", "M-2"], "merge"),
        ("split", ["M-2"], "split"),
        ("retire", ["M-1"], "retire"),
    ],
)
async def test_write_dispatches_on_the_op(op, rule_ids, method):
    writer = RecordingWriter()
    decision = RuleDecision(op=op, rule_ids=rule_ids, reason="his words")
    await writer.write(None, decision, {"M-1": FIRST, "M-2": SECOND}, 0.0, "J-1")
    assert writer.calls == [(method, op, rule_ids)]
