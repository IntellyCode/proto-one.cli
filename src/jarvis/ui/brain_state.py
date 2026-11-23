from pydantic import BaseModel, Field

from jarvis.contracts import (
    Correction,
    EndOfTurnMode,
    HeartbeatRecord,
    ListenReason,
    MaintenanceFinished,
    SdkRunRecord,
    SystemStatus,
    TurnState,
    WorkerEvent,
)

WAVE_LENGTH = 40
NOTE_LIMIT = 20


class BrainState(BaseModel):
    """Everything the brain view draws, filled from bus events by `BrainReducer`.

    `wave` holds the last `WAVE_LENGTH` microphone levels scaled to 0..1; `heard` is set by the
    first microphone frame. `muted` follows the latest frame; `user_muted` is the owner's microphone
    mute, set by the brain view and by `ListeningChanged`, and `listen_reason` is the gate's
    cause. `connection_trouble` is set while the mind reports a lost connection on the latest
    turn. `partials` maps the open utterances to their
    partial text, `partial_corrections` maps them to the spans the lexicon replaced, and `closed`
    holds the utterances a final closed. `clause` is the clause written
    in text mode. `reply` holds the clauses of the utterance `reply_utterance` whose playback
    started, each as its text, the monotonic time it started and its seconds when known.
    `workers` holds the latest event of every living or finished task of the session; a
    cancelled task and an ended companion leave it. An event's `started_ts` is the
    time its task last entered `running`. `recalled`
    holds the memory ids injected into the last turn at `recall_ts`; `beat_ts` is the time of
    the last heartbeat tick. `pulses` maps a function to the time an event last entered it.
    `spent_today` is the pulled spend of the day. `closing` is set while Jarvis shuts down; the
    passes from index `closing_from` on finished during the shutdown. `systems` holds the latest
    status of every registered system, `reported_at` the monotonic time each system last left
    the waiting and loading phases, `playing` is whether audio reaches the device or a reply is
    written, `typing` whether that reply is written, and
    `speech_active` whether the voice activity detector sees speech. `generating` is whether
    System 1 generates and `tool_running` whether one of its tool calls runs, as `MindActivity`
    reports; `transcribing` follows `TranscriptionChanged`, and `dictated` holds the utterances
    heard while it was on. `off_record` is set while
    the conversation stays off the record. `reading_paused` is set while the heartbeat's own
    reading rests. `trace_claim` and `trace` hold the last trace shown on
    the work page: the claim and its source lines, shown at `trace_ts`. `provisional` maps each
    utterance System 1 has started a reply on to its words until the recorded turn or a
    withdrawal moves it out, `provisional_end` maps each of them to the end time of its last word,
    `shown_until` maps each withdrawn utterance to that end time, the words before it staying on
    the transcript, and `notes` holds the last `NOTE_LIMIT` queue
    notes as the time, kind and text of each.
    """

    turn_state: TurnState = "idle"
    wave: list[float] = Field(default_factory=lambda: [0.0] * WAVE_LENGTH)
    heard: bool = False
    muted: bool = False
    user_muted: bool = False
    listen_reason: ListenReason | None = None
    connection_trouble: bool = False
    partials: dict[str, str] = {}
    partial_corrections: dict[str, list[Correction]] = {}
    closed: set[str] = set()
    clause: str | None = None
    reply: list[tuple[str, float, float | None]] = []
    reply_utterance: str | None = None
    turns: int = 0
    latency_ms: float | None = None
    end_mode: EndOfTurnMode | None = None
    user_ts: float | None = None
    spoke_ts: float | None = None
    workers: dict[str, WorkerEvent] = {}
    recalled: list[str] = []
    recall_ts: float = 0.0
    beat_ts: float = 0.0
    beats: list[HeartbeatRecord] = []
    passes: list[MaintenanceFinished] = []
    runs: list[SdkRunRecord] = []
    pulses: dict[str, float] = {}
    spent_today: float = 0.0
    closing: bool = False
    closing_from: int = 0
    systems: dict[str, SystemStatus] = {}
    reported_at: dict[str, float] = {}
    playing: bool = False
    typing: bool = False
    generating: bool = False
    tool_running: bool = False
    transcribing: bool = False
    dictated: set[str] = set()
    speech_active: bool = False
    off_record: bool = False
    reading_paused: bool = False
    trace_claim: str | None = None
    trace: list[str] = []
    trace_ts: float = 0.0
    provisional: dict[str, str] = {}
    provisional_end: dict[str, float] = {}
    shown_until: dict[str, float] = {}
    notes: list[tuple[float, str, str]] = []
