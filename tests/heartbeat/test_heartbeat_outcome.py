import pytest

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
