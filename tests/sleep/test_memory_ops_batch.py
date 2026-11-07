import pytest
from pydantic import ValidationError

from jarvis.sleep.memory_ops_batch import MemoryOpsBatch


def test_decisions_parse_with_absent_target_and_text():
    batch = MemoryOpsBatch.model_validate(
        {
            "decisions": [
                {"candidate_index": 0, "op": "update", "target_id": "M-1", "text": "new"},
                {"candidate_index": 1, "op": "none"},
            ]
        }
    )
    assert [decision.op for decision in batch.decisions] == ["update", "none"]
    assert batch.decisions[1].target_id is None
    assert batch.decisions[1].text is None


def test_unknown_op_is_rejected():
    with pytest.raises(ValidationError):
        MemoryOpsBatch.model_validate({"decisions": [{"candidate_index": 0, "op": "delete"}]})
