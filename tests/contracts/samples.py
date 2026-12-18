from jarvis.contracts import (
    ConversationRecord,
    Correction,
    Heard,
    HeardRun,
    Injection,
    Intention,
    LexiconAlias,
    LexiconTerm,
    Memory,
    PauseRecord,
    Person,
    Place,
    PlaybackCut,
    Reply,
    SdkRunRecord,
    SignalLine,
    SpeechProposal,
    SpokenClause,
    SpokenResult,
    SystemStatus,
    Token,
    TurnRecord,
    TurnView,
    WikiPage,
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
    bridge_source="clip_bank",
    bridge_text="Right,",
    task_id=None,
    user_valence=0.2,
    user_arousal=None,
    affect_conf=0.5,
    injected_ids=["M-1", "M-2"],
    created_ts=TS + 2.1,
)

PAUSE_RECORD = PauseRecord(
    pause_id="P-1",
    conversation_id="C-1",
    turn_id="T-1",
    started_ts=TS,
    ended_ts=TS + 0.8,
    verdict="commit",
    end_of_turn_mode="late_commit",
    ticks=[{"p_audio": 0.4, "gaze": "agent", "action": "hold"}],
    outcome="committed",
)

MEMORY = Memory(
    id="M-1",
    kind="fact",
    text="Alex studies physics at university.",
    attrs={"subject": "Alex"},
    importance=0.8,
    last_accessed_ts=TS,
    created_ts=TS,
    valid_from=None,
    valid_to=None,
    supersedes_id=None,
    status="active",
    source_turn_ids=["T-1"],
    scope=None,
)


SPEECH_PROPOSAL = SpeechProposal(
    proposal_id="Q-1",
    source="session",
    source_ref="S-1",
    priority=3,
    injection=Injection(
        kind="session", lines=["[Session build]: finished all its work."], source_ref="S-1"
    ),
    evidence_ids=["S-1"],
    created_ts=TS,
    expires_ts=TS + 600.0,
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
    n_turns=3,
    ingested_ts=None,
    captured_ts=None,
)

TOKEN = Token(text=" hel", start_ts=TS, end_ts=TS + 0.1, confidence=0.93)

CORRECTION = Correction(
    raw_span="nights",
    term="Knight",
    term_id="L-1",
    alias_id="AL-1",
    method="alias",
    cost=0.12,
    start_ts=TS,
    end_ts=TS + 0.4,
)

TURN_VIEW = TurnView(state="user_thinking")


WIKI_PAGE = WikiPage(
    path="AmbiguityWiki/wiki/sources/knight.md",
    section="AmbiguityWiki",
    level="source",
    title="Risk, Uncertainty and Profit",
    authors=["Knight, F. H."],
    year=1921,
    tags=["knightian-uncertainty"],
    links=["knightian-uncertainty"],
    sha256="ab" * 32,
    text="# Risk, Uncertainty and Profit\n",
)

LEXICON_TERM = LexiconTerm(
    term_id="L-1",
    term="Knight",
    kind="name",
    source="wiki",
    state="active",
    hits=3,
    created_ts=TS,
    last_seen_ts=None,
)

LEXICON_ALIAS = LexiconAlias(
    alias_id="AL-1",
    term_id="L-1",
    alias="nights",
    state="candidate",
    confidence=0.8,
    evidence=[{"turn_id": "T-1", "conversation_id": "C-1", "raw_span": "nights"}],
    n_conversations=1,
    hits=0,
    undone=0,
    created_ts=TS,
    accepted_ts=None,
    retired_ts=None,
    retired_reason=None,
)


TURN_RECORD_V2 = TURN_RECORD.model_copy(
    update={
        "utterance_id": "U-1",
        "raw_text": "Here is the answer.",
        "corrections": [CORRECTION],
        "humour_types": ["understatement"],
    }
)

PAUSE_RECORD_V2 = PAUSE_RECORD.model_copy(
    update={
        "mode": "patient",
        "rule_version": "eot-2",
        "audio_path": "data/pause_audio/P-1.flac",
        "censored": True,
    }
)


TURN_RECORD_V3 = TURN_RECORD.model_copy(update={"person_id": "P-1", "addressee_id": "owner"})

SIGNAL_LINE = SignalLine(tag="Person", label="Alex", text="Who wrote that paper?")

REPLY = Reply(text="It was Landau?", humour=["deadpan_number"], nothing=False)

PERSON = Person(person_id="P-1", name=None, guest_number=1, created_ts=TS, last_spoken_ts=TS + 30.0)


HEARD_RUN = HeardRun(
    person_id=None,
    display="Guest 1",
    band="unknown",
    text="I think it was Landau.",
    start_ts=TS,
    end_ts=TS + 1.4,
)

HEARD = Heard(runs=[HEARD_RUN])

SYSTEM_STATUS = SystemStatus(system="parakeet", status="ready", detail=None, took_s=1.2)

SPOKEN_CLAUSE = SpokenClause(text="It was Landau.", lane="answer")


INJECTION = Injection(kind="status", lines=["[Status]: the reload succeeded."], source_ref="R-1")


PLACE = Place(path="notes", what="reading notes", last_used_ts=TS, uses=2, created_ts=TS)

INTENTION = Intention(
    intention_id="I-1",
    text="ask about the draft",
    trigger="clock",
    due_ts=TS + 60.0,
    cue=None,
    status="open",
    created_ts=TS,
)


RECORDS = [
    WORD,
    TURN_RECORD,
    PAUSE_RECORD,
    MEMORY,
    SPEECH_PROPOSAL,
    SPOKEN_RESULT,
    PLAYBACK_CUT,
    SDK_RUN_RECORD,
    CONVERSATION_RECORD,
    TOKEN,
    CORRECTION,
    TURN_VIEW,
    WIKI_PAGE,
    LEXICON_TERM,
    LEXICON_ALIAS,
    TURN_RECORD_V2,
    PAUSE_RECORD_V2,
    TURN_RECORD_V3,
    SIGNAL_LINE,
    REPLY,
    PERSON,
    HEARD_RUN,
    HEARD,
    SYSTEM_STATUS,
    SPOKEN_CLAUSE,
    INJECTION,
    PLACE,
    INTENTION,
]
