from jarvis.contracts import (
    Appraisal,
    AppraisalDraft,
    ConversationRecord,
    Correction,
    Evidence,
    Expression,
    FaceFrame,
    GistDraft,
    Heard,
    HeardRun,
    HeartbeatRecord,
    HumourAttempt,
    Injection,
    Intention,
    LexiconAlias,
    LexiconRevision,
    LexiconTerm,
    Memory,
    MemoryOp,
    PauseRecord,
    Person,
    PersonalityVersion,
    Place,
    PlaceNote,
    PlaybackCut,
    Prediction,
    PredictionDraft,
    PredictionGrade,
    PrincipleRevision,
    RecalledItem,
    Reply,
    SdkRunRecord,
    SignalLine,
    SpeakerLabel,
    SpeechProposal,
    SpokenClause,
    SpokenResult,
    SystemStatus,
    TaskRequest,
    Thought,
    Token,
    Trait,
    TraitRevision,
    TurnRecord,
    TurnSignal,
    TurnView,
    VoiceProfile,
    WikiPage,
    Word,
    WorkerQuestion,
    WorkerTaskRecord,
)

TS = 1_762_400_000.0

WORD = Word(text="hello", start_ts=TS, end_ts=TS + 0.3)

FACE_FRAME = FaceFrame(
    ts=TS,
    face_present=True,
    gaze="screen",
    gaze_conf=0.9,
    head_yaw_deg=4.5,
    head_pitch_deg=None,
    jaw_open=0.05,
    brow_lowerer=0.1,
    eyes_closed=None,
    lip_corner_pull=0.2,
    upper_lip_raiser=0.0,
    mouth_funnel_or_pucker=0.01,
)

EXPRESSION = Expression(top_label="neutral", valence=0.1, arousal=0.3, conf=0.8)

TURN_RECORD = TurnRecord(
    turn_id="T-1",
    conversation_id="C-1",
    speaker="assistant",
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
    text="Denis studies at university.",
    attrs={"subject": "Denis"},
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

MEMORY_OP = MemoryOp(
    op="add",
    kind="preference",
    target_id=None,
    text="Prefers short answers.",
    importance=0.6,
    confidence=None,
    scope="conversation",
)

RECALLED_ITEM = RecalledItem(
    ref="M-1",
    source="memory",
    kind="fact",
    text="Denis studies at university.",
    created_ts=TS,
    confidence=0.7,
    score=0.83,
)

PRINCIPLE_REVISION = PrincipleRevision(
    rev_id="R-1",
    principle_id="M-3",
    version=2,
    op="reword",
    author="lessons",
    model="sonnet",
    effort="medium",
    reason="Clearer wording.",
    old_text="Be brief.",
    new_text="Answer in two sentences unless asked for more.",
    old_attrs=None,
    new_attrs={"stage": "principle"},
    parent_ids=[],
    observation_ids=["M-4"],
    ts=TS,
    run_id="S-1",
)

TASK_REQUEST = TaskRequest(
    task_id="K-1",
    conversation_id="C-1",
    origin_turn_id="T-1",
    question="What does the wiki say about ambiguity aversion?",
    kind="research",
    effort="high",
    created_ts=TS,
    started_by="quick",
)

WORKER_TASK_RECORD = WorkerTaskRecord(
    **TASK_REQUEST.model_dump(),
    status="done",
    started_ts=TS + 1.0,
    finished_ts=TS + 90.0,
    speech="The wiki defines it as a preference for known risks.",
    detail="Long form detail.",
    sources=["AmbiguityWiki/aversion.md"],
    cost_usd=0.42,
    error=None,
    injected_ids=["M-1"],
)

SPEECH_PROPOSAL = SpeechProposal(
    proposal_id="Q-1",
    source="worker",
    source_ref="K-1",
    priority=3,
    injection=Injection(
        kind="task", lines=["[Task]: The research is done."], source_ref="K-1"
    ),
    evidence_ids=["K-1"],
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
    role="worker",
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

HEARTBEAT_RECORD = HeartbeatRecord(
    tick_id="H-1",
    tick_type="wiki_read",
    ts=TS,
    page="PoliticalRiskWiki/index.md",
    outcome="finding",
    summary="A new link between two pages.",
    question="Should the pages be merged?",
    importance=8,
    proposal_id="Q-2",
    cost_usd=0.03,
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

TURN_VIEW = TurnView(
    state="user_thinking", p_end=0.42, hold_reason="low_p_end", held_since_ts=TS
)

GIST_DRAFT = GistDraft(
    text="Knight separates risk from uncertainty.\n\nThe page argues the distinction matters.",
    cues=["Knight", "risk", "uncertainty"],
    relation="defines",
    concept_slugs=["knightian-uncertainty"],
)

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

LEXICON_REVISION = LexiconRevision(
    rev_id="X-1",
    person_id="owner",
    target_id="AL-1",
    op="propose_alias",
    author="curator",
    model="sonnet",
    reason="Heard twice as nights.",
    evidence=[],
    confidence=0.8,
    run_id="S-1",
    ts=TS,
)

APPRAISAL_DRAFT = AppraisalDraft(
    source_ref="H-1",
    episode="Jarvis read a page on source functions.",
    quote="Source functions convert subjective probabilities into willingness to bet.",
    novelty="surprising",
    prediction_id="PR-1",
    prediction_outcome="partial",
    concern_ids=["K-understand"],
    conduciveness="helps",
    agency="author",
    coping="within_reach",
    norm_fit="fits",
    norm_commit_id=None,
    feeling="fascination",
    salience=2,
    elegance=2,
    elegance_reason="One idea explains several results.",
    humour_type=None,
    bearing=[{"family": "taste_ideas", "trait_id": None, "direction": "unifying ideas", "sign": 1}],
    reason="I like an idea that explains several results at once.",
)

PREDICTION_DRAFT = PredictionDraft(topic="source functions", text="It measures ambiguity.")

PREDICTION_GRADE = PredictionGrade(
    prediction_id="PR-1", outcome="partial", evidence_quote="a tractable method"
)

APPRAISAL = Appraisal(
    **APPRAISAL_DRAFT.model_dump(exclude={"humour_type"}),
    appraisal_id="A-1",
    ts=TS,
    source_kind="heartbeat_read",
    conversation_id=None,
    signal_ids=["T-1"],
    weight=0.3,
    model="sonnet",
    effort="low",
    run_id="S-1",
    status="expired",
)

PREDICTION = Prediction(
    prediction_id="PR-1",
    ts=TS,
    topic="source functions",
    source_ref="H-1",
    text="It measures ambiguity.",
    outcome="partial",
    evidence_quote="a tractable method",
    graded_ts=TS + 30.0,
    quote_verified=True,
)

TURN_SIGNAL = TurnSignal(
    turn_id="T-1", signal="laughter", confidence=0.5, detector="text_cues", ts=TS
)

HUMOUR_ATTEMPT = HumourAttempt(turn_id="T-1", type="understatement", outcome="landed", ts=TS)

TRAIT = Trait(
    trait_id="TR-1",
    family="character",
    text="I am curious about mechanisms.",
    example=None,
    strength=0.8,
    stage="seed",
    origin="seed_core",
    version=1,
    scope_tags=["chat"],
    appraisal_ids=["A-1"],
    counter_ids=[],
    pressure=1.5,
    n_sessions=2,
    first_ts=TS,
    last_support_ts=TS,
    cooldown_until=None,
    pinned=True,
    lp_score=None,
    attempts=None,
    landed=None,
    created_ts=TS,
    updated_ts=TS,
)

TRAIT_REVISION = TraitRevision(
    rev_id="RV-1",
    trait_id="TR-1",
    version=1,
    op="create",
    author="personality:seed",
    model=None,
    effort=None,
    reason="Seeded from Temperament.",
    old_text=None,
    new_text="I am curious about mechanisms.",
    old_strength=None,
    new_strength=0.8,
    appraisal_ids=[],
    parent_ids=[],
    personality_version="PV-1",
    before_hash="cd" * 32,
    ts=TS,
    run_id=None,
)

PERSONALITY_VERSION = PersonalityVersion(
    version_id="PV-1",
    ts=TS,
    trait_hash="cd" * 32,
    block_text="## Who I am now\n- I am curious about mechanisms. (TR-1)",
    rev_ids=["RV-1"],
    probe_scores={"paraphrase_agreement": 0.9},
    status="active",
    parent_version=None,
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

HEARTBEAT_RECORD_V2 = HEARTBEAT_RECORD.model_copy(
    update={
        "gist": GIST_DRAFT,
        "gist_ingested": True,
        "prediction_id": "PR-1",
        "appraisal_id": "A-1",
    }
)

WORKER_TASK_RECORD_V2 = WORKER_TASK_RECORD.model_copy(update={"gisted_ts": TS + 120.0})

MEMORY_OP_V2 = MEMORY_OP.model_copy(update={"op": "annotate", "kind": "gist"})

TURN_RECORD_V3 = TURN_RECORD.model_copy(update={"person_id": "P-1", "addressee_id": "owner"})

SIGNAL_LINE = SignalLine(tag="Person", label="Denis", text="Who wrote that paper?")

REPLY = Reply(text="It was Landau?", humour=["deadpan_number"], nothing=False)

PERSON = Person(
    person_id="P-1", name=None, guest_number=1, created_ts=TS, last_spoken_ts=TS + 30.0
)

VOICE_PROFILE = VoiceProfile(
    person_id="P-1",
    centroid=[0.6, 0.8],
    embeddings=[[0.6, 0.8], [0.8, 0.6]],
    n_updates=2,
    updated_ts=TS,
)

SPEAKER_LABEL = SpeakerLabel(
    segment_id="S-1",
    start_ts=TS,
    end_ts=TS + 1.4,
    person_id="owner",
    display="Denis",
    band="known",
    score=0.82,
)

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

THOUGHT = Thought(
    thought_id="R-1",
    conversation_id="C-1",
    level="second",
    text='On your line "The paper is from 2021": it is from 2019.',
    grounds="wiki page Methods/Smith2019.md, line 3",
    as_of_turn_id="T-2",
    fate="queued",
    created_ts=TS,
)

BACKGROUND_THOUGHT = THOUGHT.model_copy(update={"level": "background", "grounds": None})

INJECTION = Injection(
    kind="second_thought", lines=["[Second thought]: it is from 2019."], source_ref="R-1"
)

EVIDENCE = Evidence(path="notes/a.md", line=3, quote="the loop is narrow")

PLACE_NOTE = PlaceNote(path="notes", what="reading notes")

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

WORKER_QUESTION = WorkerQuestion(
    question_id="Q-1", task_id="K-1", core="Core 1", text="Which draft?", asked_ts=TS
)

RECORDS = [
    WORD,
    FACE_FRAME,
    EXPRESSION,
    TURN_RECORD,
    PAUSE_RECORD,
    MEMORY,
    MEMORY_OP,
    RECALLED_ITEM,
    PRINCIPLE_REVISION,
    TASK_REQUEST,
    WORKER_TASK_RECORD,
    SPEECH_PROPOSAL,
    SPOKEN_RESULT,
    PLAYBACK_CUT,
    SDK_RUN_RECORD,
    HEARTBEAT_RECORD,
    CONVERSATION_RECORD,
    TOKEN,
    CORRECTION,
    TURN_VIEW,
    GIST_DRAFT,
    WIKI_PAGE,
    LEXICON_TERM,
    LEXICON_ALIAS,
    LEXICON_REVISION,
    APPRAISAL_DRAFT,
    PREDICTION_DRAFT,
    PREDICTION_GRADE,
    APPRAISAL,
    PREDICTION,
    TURN_SIGNAL,
    HUMOUR_ATTEMPT,
    TRAIT,
    TRAIT_REVISION,
    PERSONALITY_VERSION,
    TURN_RECORD_V2,
    PAUSE_RECORD_V2,
    HEARTBEAT_RECORD_V2,
    WORKER_TASK_RECORD_V2,
    MEMORY_OP_V2,
    TURN_RECORD_V3,
    SIGNAL_LINE,
    REPLY,
    PERSON,
    VOICE_PROFILE,
    SPEAKER_LABEL,
    HEARD_RUN,
    HEARD,
    SYSTEM_STATUS,
    SPOKEN_CLAUSE,
    THOUGHT,
    BACKGROUND_THOUGHT,
    INJECTION,
    EVIDENCE,
    PLACE_NOTE,
    PLACE,
    INTENTION,
    WORKER_QUESTION,
]
