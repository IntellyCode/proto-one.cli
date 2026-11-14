import numpy as np
import pytest
from pydantic import ValidationError

from jarvis.contracts import (
    ConversationEnded,
    ConversationStarted,
    Event,
    ExchangeRecorded,
    FinalTranscript,
    HeartbeatTicked,
    HumanState,
    MaintenanceFinished,
    OffRecordChanged,
    PartialTranscript,
    PlaybackChanged,
    PresenceRollup,
    PresenceTransition,
    ProposalResolved,
    ReadingPaused,
    SdkRunRecorded,
    SpeakerLabelled,
    SpeechSegment,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    SystemStatusChanged,
    ThoughtPassed,
    ThoughtResolved,
    TraceShown,
    TurnRecorded,
    TurnStateChanged,
    UserTextSubmitted,
    VadFrame,
    WorkerEvent,
    WorkerNotice,
    WorkerStream,
)
from tests.contracts.samples import (
    CORRECTION,
    EXPRESSION,
    HEARTBEAT_RECORD,
    HEARTBEAT_RECORD_V2,
    SDK_RUN_RECORD,
    SPEAKER_LABEL,
    SYSTEM_STATUS,
    THOUGHT,
    TOKEN,
    TS,
    TURN_RECORD,
    TURN_RECORD_V2,
    WORD,
)

EVENTS = [
    VadFrame(ts=TS, prob=0.92, rms=0.03, muted=False),
    SpeechStarted(ts=TS, utterance_id="U-1", onset_ts=TS - 0.3),
    SpeechStopped(ts=TS, utterance_id="U-1", offset_ts=TS - 0.2),
    PartialTranscript(ts=TS, utterance_id="U-1", text="hello", words=[WORD]),
    PartialTranscript(ts=TS, utterance_id="U-1", text="hello", words=[WORD], tokens=[TOKEN]),
    FinalTranscript(
        ts=TS,
        utterance_id="U-1",
        text="Knight",
        raw_text="nights",
        words=[WORD],
        tokens=[TOKEN],
        corrections=[CORRECTION],
        t_start=TS - 1.0,
        t_end=TS,
        mean_confidence=0.95,
    ),
    HumanState(
        ts=TS,
        present=True,
        n_people=1,
        identity="owner",
        identity_conf=0.9,
        attention="agent",
        head_yaw_deg=2.0,
        head_pitch_deg=-5.0,
        expression=EXPRESSION,
        activity="typing",
        activity_conf=0.7,
        description="Denis is typing and looking at the screen.",
        description_source="template",
        description_age_s=0.5,
    ),
    PresenceTransition(
        ts=TS, present=True, identity="owner", attention="screen", activity="reading", conf=0.8
    ),
    PresenceRollup(
        ts=TS,
        window_start=TS - 300.0,
        present_fraction=0.9,
        dominant_activity="sitting",
        mean_valence=None,
        mean_arousal=0.2,
        n_frames_with_face=4000,
    ),
    TurnStateChanged(ts=TS, old="idle", new="user_speaking"),
    TurnRecorded(ts=TS, record=TURN_RECORD),
    UserTextSubmitted(ts=TS, text="what time is it"),
    StopRequested(ts=TS, source="key"),
    WorkerEvent(
        ts=TS,
        task_id="K-1",
        conversation_id="C-1",
        origin_turn_id="T-1",
        status="failed",
        effort="low",
        summary="Lookup failed.",
        speech=None,
        detail=None,
        sources=[],
        priority=2,
        cost_usd=None,
        error="timeout",
    ),
    WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=1, kind="call", text="Read notes/a.md"),
    WorkerEvent(
        ts=TS,
        task_id="K-2",
        conversation_id="C-1",
        origin_turn_id="T-1",
        status="done",
        effort="medium",
        summary="Read the notes.",
        speech="Read them.",
        detail=None,
        sources=[],
        priority=3,
        cost_usd=None,
        error=None,
        model="sonnet",
    ),
    WorkerNotice(
        ts=TS, task_id="K-1", core="Core 1", kind="question", text="Which draft?", question_id="Q-1"
    ),
    WorkerEvent(
        ts=TS,
        task_id="K-3",
        conversation_id="C-1",
        origin_turn_id="T-1",
        status="done",
        effort="medium",
        summary="Held for the owner.",
        speech="Held for you.",
        detail=None,
        sources=[],
        priority=3,
        cost_usd=None,
        error=None,
        by_owner=True,
    ),
    WorkerNotice(
        ts=TS,
        task_id="K-1",
        core="Core 1",
        kind="question",
        text="Which year?",
        question_id="Q-2",
        by_owner=True,
    ),
    ProposalResolved(ts=TS, proposal_id="Q-1", source_ref="K-1", outcome="delivered"),
    ConversationStarted(ts=TS, conversation_id="C-1"),
    ConversationEnded(
        ts=TS, conversation_id="C-1", started_ts=TS - 600.0, ended_ts=TS, n_turns=8
    ),
    MaintenanceFinished(
        ts=TS, role="sleep_agent", job_id="C-1", summary="Ingested 8 turns.", cost_usd=0.04
    ),
    HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD),
    HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD_V2),
    TurnRecorded(ts=TS, record=TURN_RECORD_V2),
    SdkRunRecorded(ts=TS, record=SDK_RUN_RECORD),
    SpeakerLabelled(ts=TS, utterance_id="U-1", label=SPEAKER_LABEL),
    PlaybackChanged(ts=TS, playing=True, utterance_id="U-1"),
    PlaybackChanged(ts=TS, playing=False, utterance_id=None),
    OffRecordChanged(ts=TS, on=True),
    ReadingPaused(ts=TS, paused=True),
    TraceShown(ts=TS, claim="Alex prefers the morning train", lines=["fact M-1: Alex"]),
    SystemStatusChanged(ts=TS, status=SYSTEM_STATUS),
    ExchangeRecorded(ts=TS, conversation_id="C-1", turn_id="T-2", lines=["[Said aloud]: Hi."]),
    ThoughtPassed(ts=TS, thought=THOUGHT),
    ThoughtResolved(ts=TS, thought_id="R-1", fate="voiced"),
]


@pytest.mark.parametrize("event", EVENTS, ids=lambda e: type(e).__name__)
def test_event_round_trips_through_json(event):
    assert type(event).model_validate_json(event.model_dump_json()) == event


def test_lossy_marks_exactly_the_telemetry():
    import jarvis.contracts.events as events

    classes = {
        value
        for value in vars(events).values()
        if isinstance(value, type) and issubclass(value, Event)
    }
    assert {cls for cls in classes if cls.lossy} == {
        VadFrame,
        PartialTranscript,
        HumanState,
        WorkerStream,
    }
    assert "lossy" not in VadFrame.model_fields


@pytest.mark.parametrize("event", EVENTS, ids=lambda e: type(e).__name__)
def test_event_rejects_mutation(event):
    with pytest.raises(ValidationError):
        event.ts = 0.0


def test_speech_segment_carries_its_samples_and_rejects_mutation():
    samples = np.zeros(1600, dtype=np.float32)
    event = SpeechSegment(
        ts=TS, utterance_id="U-1", segment_id="S-1", start_ts=TS - 0.1, end_ts=TS, samples=samples
    )
    assert event.samples is samples
    with pytest.raises(ValidationError):
        event.segment_id = "S-2"


def test_proposal_resolved_accepts_gate_outcome():
    event = ProposalResolved(ts=TS, proposal_id="Q-1", source_ref="K-1", outcome="deferred")
    assert event.outcome == "deferred"


def test_off_record_changed_carries_the_state():
    assert OffRecordChanged(ts=TS, on=True).on is True


def test_reading_paused_carries_the_state():
    assert ReadingPaused(ts=TS, paused=True).paused is True


def test_trace_shown_carries_the_claim_and_its_lines():
    event = TraceShown(ts=TS, claim="Alex prefers the morning train", lines=["fact M-1: Alex"])
    assert (event.claim, event.lines) == ("Alex prefers the morning train", ["fact M-1: Alex"])


def test_thought_resolved_rejects_an_unknown_fate():
    with pytest.raises(ValidationError):
        ThoughtResolved(ts=TS, thought_id="R-1", fate="forgotten")


def test_thought_resolved_carries_the_turn_that_voiced_it():
    voiced = ThoughtResolved(ts=TS, thought_id="R-1", fate="voiced", turn_id="T-2")
    assert voiced.turn_id == "T-2"
    assert ThoughtResolved(ts=TS, thought_id="R-1", fate="declined").turn_id is None


def test_partial_transcript_tokens_default_to_empty():
    event = PartialTranscript(ts=TS, utterance_id="U-1", text="hello", words=[WORD])
    assert event.tokens == []


def test_partial_transcript_defaults_audio_end_to_zero():
    event = PartialTranscript(ts=TS, utterance_id="U-1", text="hello", words=[WORD])
    assert event.audio_end_ts == 0.0


def test_worker_event_takes_the_plan_c_defaults():
    event = WorkerEvent(
        ts=TS,
        task_id="K-1",
        conversation_id="C-1",
        origin_turn_id="T-1",
        status="failed",
        effort="low",
        summary="Lookup failed.",
        speech=None,
        detail=None,
        sources=[],
        priority=2,
        cost_usd=None,
        error="timeout",
    )
    assert event.round == 1
    assert event.deliver == "now"
    assert event.evidence_note is None
    assert event.evidence_misses == []
    assert event.places == []


def test_a_worker_event_validates_without_a_kind():
    event = WorkerEvent(
        ts=TS,
        task_id="K-1",
        conversation_id="C-1",
        origin_turn_id="T-1",
        status="failed",
        effort="low",
        summary="Lookup failed.",
        speech=None,
        detail=None,
        sources=[],
        priority=2,
        cost_usd=None,
        error="timeout",
    )
    assert (event.task_id, event.status) == ("K-1", "failed")
    assert "kind" not in WorkerEvent.model_fields


def test_worker_notice_carries_no_question_by_default():
    event = WorkerNotice(ts=TS, task_id="K-1", core="Core 1", kind="quiet", text="Working.")
    assert event.question_id is None


def test_worker_events_and_notices_default_by_owner_false():
    event = WorkerEvent(
        ts=TS,
        task_id="K-1",
        conversation_id="C-1",
        origin_turn_id="T-1",
        status="failed",
        effort="low",
        summary="Lookup failed.",
        speech=None,
        detail=None,
        sources=[],
        priority=2,
        cost_usd=None,
        error="timeout",
    )
    notice = WorkerNotice(ts=TS, task_id="K-1", core="Core 1", kind="quiet", text="Working.")
    assert event.by_owner is False
    assert notice.by_owner is False


def test_final_transcript_requires_raw_text_tokens_and_corrections():
    with pytest.raises(ValidationError) as error:
        FinalTranscript(
            ts=TS,
            utterance_id="U-1",
            text="hello",
            words=[WORD],
            t_start=TS - 1.0,
            t_end=TS,
            mean_confidence=None,
        )
    missing = {e["loc"][0] for e in error.value.errors() if e["type"] == "missing"}
    assert missing == {"raw_text", "tokens", "corrections"}
