import pytest
from pydantic import ValidationError

from jarvis.lessons.rule_decision import RuleDecision


def test_a_rule_decision_reads_its_op_and_defaults_the_lists():
    decision = RuleDecision.model_validate(
        {"op": "retire", "rule_ids": ["M-1"], "retired_reason": "dormant",
         "reason": "no recent situation"}
    )
    assert (decision.op, decision.rule_ids) == ("retire", ["M-1"])
    assert (decision.texts, decision.examples, decision.observation_ids) == ([], [], [])
    assert decision.retired_reason == "dormant"


def test_a_rule_decision_rejects_an_unknown_op():
    with pytest.raises(ValidationError):
        RuleDecision.model_validate({"op": "restore", "rule_ids": ["M-1"], "reason": "x"})
