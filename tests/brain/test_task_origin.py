import pytest
from pydantic import ValidationError

from jarvis.brain.task_origin import TaskOrigin


def test_an_origin_holds_its_three_ids():
    origin = TaskOrigin(
        conversation_id="C-1",
        origin_turn_id="T-1",
        requester_turn_id="T-2",
    )
    assert origin.conversation_id == "C-1"
    assert origin.origin_turn_id == "T-1"
    assert origin.requester_turn_id == "T-2"


def test_an_origin_takes_none_for_each_id():
    origin = TaskOrigin(
        conversation_id=None,
        origin_turn_id=None,
        requester_turn_id=None,
    )
    assert origin.model_dump() == {
        "conversation_id": None,
        "origin_turn_id": None,
        "requester_turn_id": None,
    }


def test_an_origin_requires_every_field():
    with pytest.raises(ValidationError):
        TaskOrigin(conversation_id="C-1")
