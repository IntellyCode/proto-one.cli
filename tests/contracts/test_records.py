import json

import pytest
from pydantic import ValidationError

from jarvis.contracts import (
    AppraisalDraft,
    Briefing,
    Evidence,
    FileEntry,
    FoundFiles,
    HandoverState,
    HeartbeatRecord,
    Injection,
    Intention,
    Memory,
    PauseRecord,
    Place,
    PlaybackCut,
    TaskRequest,
    Thought,
    Trait,
    TurnRecord,
    TurnView,
    WaitingFinding,
    WorkerTaskRecord,
)
from tests.character.samples import draft
from tests.contracts.samples import (
    EVIDENCE,
    HEARTBEAT_RECORD_V2,
    INJECTION,
    INTENTION,
    MEMORY,
    PAUSE_RECORD_V2,
    PLACE,
    RECORDS,
    TASK_REQUEST,
    THOUGHT,
    TRAIT,
    TS,
    TURN_RECORD,
    TURN_RECORD_V2,
    WORKER_TASK_RECORD,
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


def test_a_task_request_takes_the_plan_c_defaults():
    record = TaskRequest.model_validate(
        TASK_REQUEST.model_dump(
            exclude={"said", "done_when", "cwd", "writes", "deliver", "session_id"}
        )
    )
    assert record.said == ""
    assert record.done_when == ""
    assert record.cwd is None
    assert record.writes == []
    assert record.deliver == "now"
    assert record.session_id is None


def test_a_task_request_defaults_model_none_and_round_one():
    record = TaskRequest.model_validate(TASK_REQUEST.model_dump(exclude={"model", "round"}))
    assert (record.model, record.round) == (None, 1)


def test_a_worker_task_record_takes_the_plan_c_defaults():
    record = WorkerTaskRecord.model_validate(
        WORKER_TASK_RECORD.model_dump(
            exclude={
                "said",
                "done_when",
                "cwd",
                "writes",
                "deliver",
                "session_id",
                "round",
                "evidence",
                "evidence_note",
                "evidence_misses",
                "places",
                "held",
            }
        )
    )
    assert record.round == 1
    assert record.evidence == []
    assert record.evidence_note is None
    assert record.evidence_misses == []
    assert record.places == []
    assert record.held is False


def test_evidence_takes_no_line_by_default():
    assert Evidence(path=EVIDENCE.path, quote=EVIDENCE.quote).line is None


def test_place_is_current_until_it_is_found_gone():
    record = Place.model_validate(PLACE.model_dump(exclude={"stale_ts"}))
    assert record.stale_ts is None


def test_intention_takes_the_say_kind_by_default():
    record = Intention.model_validate(
        INTENTION.model_dump(exclude={"kind", "done_ts", "turn_id", "task_id"})
    )
    assert (record.kind, record.done_ts, record.turn_id, record.task_id) == (
        "say",
        None,
        None,
        None,
    )


def test_heard_words_takes_the_played_share_of_the_clause():
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="we meet at seven tonight",
        fraction_played=0.6,
        spoken_prefix="we meet at",
    )
    assert cut.heard_words == "we meet at"


def test_heard_words_is_empty_before_the_first_word():
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="we meet at seven tonight",
        fraction_played=0.05,
        spoken_prefix="",
    )
    assert cut.heard_words == ""


def test_briefing_is_unread_and_unoffered_by_default():
    briefing = Briefing(day="2026-11-13", text="The letter came.", created_ts=TS)
    assert (briefing.offered_ts, briefing.read_ts) == (None, None)


def test_waiting_finding_is_unsurfaced_by_default():
    finding = WaitingFinding(
        finding_id="W-1",
        source="heartbeat",
        source_ref="H-1",
        text="A page links two ideas.",
        created_ts=TS,
        expires_ts=TS + 1_814_400.0,
    )
    assert (finding.surfaced_ts, finding.surfaced_conversation_id) == (None, None)


def test_a_task_request_refuses_an_unknown_delivery():
    with pytest.raises(ValidationError):
        TaskRequest.model_validate(TASK_REQUEST.model_dump() | {"deliver": "later"})


def test_an_appraisal_draft_holds_the_owner_agency_as_the_stored_value():
    complete = draft("T-1")
    owner = AppraisalDraft.model_validate({**complete, "agency": "owner"})
    assert owner.agency == "denis"
    author = AppraisalDraft.model_validate({**complete, "agency": "author"})
    assert author.agency == "author"


def test_file_entry_rejects_an_unknown_kind():
    with pytest.raises(ValidationError):
        FileEntry(path="/a", kind="link", size=None, modified=0.0)


def test_file_entry_opened_defaults_to_none():
    entry = FileEntry(path="/a", kind="file", size=1, modified=0.0)
    assert entry.opened is None


def test_found_files_holds_its_entries_in_order():
    first = FileEntry(path="/a", kind="file", size=1, modified=0.0)
    second = FileEntry(path="/b", kind="folder", size=None, modified=0.0)
    found = FoundFiles(entries=[first, second], total=2, status="complete")
    assert found.entries == [first, second]
    assert FoundFiles.model_validate_json(found.model_dump_json()) == found


def test_found_files_rejects_an_unknown_status():
    entry = FileEntry(path="/a", kind="file", size=1, modified=0.0)
    with pytest.raises(ValidationError):
        FoundFiles(entries=[entry], total=1, status="partial")
