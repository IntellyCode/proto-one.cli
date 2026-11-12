import pytest
from pydantic import ValidationError

from jarvis.memory.stored_thought import StoredThought

ROW = {
    "thought_id": "R-1",
    "conversation_id": "C-1",
    "level": "second",
    "text": "The paper is from 2019.",
    "grounds": "Methods/Smith2019.md, line 3",
    "as_of_turn_id": "T-1",
    "fate": "voiced",
    "created_ts": 1.0,
    "fate_ts": 2.0,
    "voiced_turn_id": "T-2",
    "outcome": "welcomed",
    "target": "content",
}


def test_a_stored_row_with_its_labels_validates():
    thought = StoredThought.model_validate(ROW)
    assert (thought.outcome, thought.target) == ("welcomed", "content")


def test_an_unknown_outcome_raises():
    with pytest.raises(ValidationError):
        StoredThought.model_validate({**ROW, "outcome": "enjoyed"})
