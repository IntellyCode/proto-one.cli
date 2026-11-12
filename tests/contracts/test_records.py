import json

import pytest
from pydantic import ValidationError

from jarvis.contracts import (
    HandoverState,
    HeartbeatRecord,
    Injection,
    Memory,
    PauseRecord,
    Thought,
    Trait,
    TurnRecord,
    TurnView,
    WorkerTaskRecord,
)
from tests.contracts.samples import (
    HEARTBEAT_RECORD_V2,
    INJECTION,
    MEMORY,
    PAUSE_RECORD_V2,
    RECORDS,
    THOUGHT,
    TRAIT,
    TURN_RECORD,
    TURN_RECORD_V2,
    WORKER_TASK_RECORD_V2,
)


def test_thought_rejects_an_unknown_level_or_fate():
    data = THOUGHT.model_dump()
    with pytest.raises(ValidationError):
        Thought.model_validate(data | {"level": "loud"})
    with pytest.raises(ValidationError):
        Thought.model_validate(data | {"fate": "forgotten"})


def test_injection_rejects_an_unknown_kind():
    with pytest.raises(ValidationError):
        Injection.model_validate(INJECTION.model_dump() | {"kind": "rumour"})


def test_handover_state_room_defaults_to_empty():
    state = HandoverState(summary=None, lines=[], pending=[])
    assert state.room == []


@pytest.mark.parametrize("record", RECORDS, ids=lambda r: type(r).__name__)
def test_record_round_trips_through_json(record):
    assert type(record).model_validate_json(record.model_dump_json()) == record


def test_turn_record_defaults():
    data = TURN_RECORD.model_dump(exclude={"was_interrupted", "injected_ids"})
    record = TurnRecord(**data)
    assert record.was_interrupted is False
    assert record.injected_ids == []


def test_memory_defaults():
    data = MEMORY.model_dump(exclude={"strength", "access_count", "confidence"})
    memory = Memory(**data)
    assert (memory.strength, memory.access_count, memory.confidence) == (1.0, 0, 0.7)


def test_turn_view_takes_the_low_p_end_hold_alone():
    view = TurnView(state="user_thinking", p_end=0.1, hold_reason="low_p_end", held_since_ts=None)
    assert view.hold_reason == "low_p_end"
    with pytest.raises(ValidationError):
        TurnView(state="user_thinking", p_end=0.1, hold_reason="filler", held_since_ts=None)


def test_round_two_turn_record_takes_the_new_defaults():
    old = _round_one_json(TURN_RECORD, {"person_id", "addressee_id"})
    record = TurnRecord.model_validate_json(old)
    assert (record.person_id, record.addressee_id) == (None, None)


def test_literal_field_rejects_unknown_value():
    with pytest.raises(ValidationError):
        TurnRecord(**{**TURN_RECORD.model_dump(), "speaker": "narrator"})


def _round_one_json(record, new_fields: set[str]) -> str:
    return json.dumps(record.model_dump(mode="json", exclude=new_fields))


def test_round_one_turn_record_json_takes_the_new_defaults():
    old = _round_one_json(
        TURN_RECORD_V2, {"utterance_id", "raw_text", "corrections", "humour_types"}
    )
    record = TurnRecord.model_validate_json(old)
    assert (record.utterance_id, record.raw_text, record.corrections, record.humour_types) == (
        None,
        None,
        [],
        [],
    )


def test_round_one_pause_record_json_takes_the_new_defaults():
    old = _round_one_json(PAUSE_RECORD_V2, {"mode", "rule_version", "audio_path", "censored"})
    record = PauseRecord.model_validate_json(old)
    assert (record.mode, record.rule_version, record.audio_path, record.censored) == (
        "normal",
        "fusion-1",
        None,
        False,
    )


def test_round_one_heartbeat_record_json_takes_the_new_defaults():
    old = _round_one_json(
        HEARTBEAT_RECORD_V2, {"gist", "gist_ingested", "prediction_id", "appraisal_id"}
    )
    record = HeartbeatRecord.model_validate_json(old)
    assert (record.gist, record.gist_ingested, record.prediction_id, record.appraisal_id) == (
        None,
        False,
        None,
        None,
    )


def test_round_one_worker_task_record_json_takes_the_new_default():
    old = _round_one_json(WORKER_TASK_RECORD_V2, {"gisted_ts"})
    assert WorkerTaskRecord.model_validate_json(old).gisted_ts is None


def test_trait_defaults():
    data = TRAIT.model_dump(
        exclude={"scope_tags", "appraisal_ids", "counter_ids", "pressure", "n_sessions", "pinned"}
    )
    trait = Trait(**data)
    assert (trait.scope_tags, trait.appraisal_ids, trait.counter_ids) == ([], [], [])
    assert (trait.pressure, trait.n_sessions, trait.pinned) == (0.0, 0, False)


def test_humour_types_reject_unknown_type():
    with pytest.raises(ValidationError):
        TurnRecord(**{**TURN_RECORD.model_dump(), "humour_types": ["slapstick"]})
