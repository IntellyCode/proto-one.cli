import pytest
from pydantic import ValidationError

from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome


def make(**fields) -> HeartbeatOutcome:
    defaults = dict(
        outcome="quiet",
        summary="The page was read.",
        question=None,
        worth_saying=False,
        importance=5,
        instruction=None,
        gist=None,
        grade=None,
        appraisal=None,
    )
    defaults.update(fields)
    return HeartbeatOutcome(**defaults)


def test_a_finding_worth_saying_needs_an_instruction():
    with pytest.raises(ValueError, match="worth saying"):
        make(outcome="finding", worth_saying=True, instruction=None)


def test_a_quiet_outcome_holds_no_instruction():
    quiet = make(outcome="quiet", worth_saying=False, instruction=None)
    assert quiet.instruction is None
    assert quiet.worth_saying is False


def test_importance_runs_from_zero_to_ten():
    assert make(importance=0).importance == 0
    assert make(importance=10).importance == 10
    with pytest.raises(ValidationError):
        make(importance=11)
