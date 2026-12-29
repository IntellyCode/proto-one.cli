from jarvis.contracts import (
    ConversationRecord,
    Correction,
    Intention,
    Line,
    Notice,
    PlaybackCut,
    SdkRunRecord,
    SignalLine,
    SpokenClause,
    SpokenResult,
    SystemStatus,
    Token,
    TurnRecord,
    TurnView,
    Word,
)

TS = 1_762_400_000.0

WORD = Word(text="hello", start_ts=TS, end_ts=TS + 0.3)


TURN_RECORD = TurnRecord(
    turn_id="T-1",
    conversation_id="C-1",
    speaker="assistant",
    source="system1",
    channel="voice",
    t_start=TS,
    t_end=TS + 2.0,
    text="Here is the answer.",
    was_interrupted=True,
    interrupted_at_fraction=0.4,
    latency_to_first_audio_ms=620.0,
    stt_mean_confidence=None,
    end_of_turn_mode="confident",
    created_ts=TS + 2.1,
)

PLAYBACK_CUT = PlaybackCut(
    utterance_id="U-1",
    clause_index=0,
    clause_text="Here is the answer.",
    fraction_played=0.5,
    spoken_prefix="Right, here is",
)

SPOKEN_RESULT = SpokenResult(
    utterance_id="U-1",
    text_spoken="Right, here is",
    first_audio_ts=TS + 0.6,
    finished_ts=TS + 1.5,
    was_stopped=True,
    cut=PLAYBACK_CUT,
)

SDK_RUN_RECORD = SdkRunRecord(
    run_id="S-1",
    role="responder",
    model="claude-opus",
    effort="high",
    job_id="K-1",
    started_ts=TS,
    finished_ts=TS + 90.0,
    num_turns=12,
    cost_usd=0.42,
    stop_reason="end_turn",
    is_error=False,
)


CONVERSATION_RECORD = ConversationRecord(
    conversation_id="C-1",
    started_ts=TS,
    ended_ts=None,
)

TOKEN = Token(text=" hel", start_ts=TS, end_ts=TS + 0.1, confidence=0.93)

CORRECTION = Correction(
    raw_span="nights",
    term="Knight",
    method="alias",
    cost=0.12,
    start_ts=TS,
    end_ts=TS + 0.4,
)

TURN_VIEW = TurnView(state="user_thinking")


TURN_RECORD_V2 = TURN_RECORD.model_copy(
    update={
        "utterance_id": "U-1",
        "raw_text": "Here is the answer.",
        "corrections": [CORRECTION],
    }
)

SIGNAL_LINE = SignalLine(tag="Person", label="Alex", text="Who wrote that paper?")


LINE = Line(text="I think it was Landau.", unsure=["Landau"])

SYSTEM_STATUS = SystemStatus(system="parakeet", status="ready", detail=None, took_s=1.2)

SPOKEN_CLAUSE = SpokenClause(text="It was Landau.")


NOTICE = Notice(ts=TS, key="R-1", kind="status", text="[Status]: the reload succeeded.")


INTENTION = Intention(
    intention_id="I-1",
    text="ask about the draft",
    due_ts=TS + 60.0,
    status="open",
    created_ts=TS,
)


RECORDS = [
    WORD,
    TURN_RECORD,
    SPOKEN_RESULT,
    PLAYBACK_CUT,
    SDK_RUN_RECORD,
    CONVERSATION_RECORD,
    TOKEN,
    CORRECTION,
    TURN_VIEW,
    TURN_RECORD_V2,
    SIGNAL_LINE,
    LINE,
    SYSTEM_STATUS,
    SPOKEN_CLAUSE,
    NOTICE,
    INTENTION,
]
