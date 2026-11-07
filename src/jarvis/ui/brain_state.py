from pydantic import BaseModel, Field

from jarvis.contracts import (
    EndOfTurnMode,
    HeartbeatRecord,
    MaintenanceFinished,
    SdkRunRecord,
    TurnState,
    WorkerEvent,
)

WAVE_LENGTH = 40


class BrainState(BaseModel):
    """Everything the brain view draws, filled from bus events by `BrainReducer`.

    `wave` holds the last `WAVE_LENGTH` microphone levels scaled to 0..1; `heard` is set by the
    first microphone frame. `muted` follows the latest frame; `user_muted` is Denis's microphone
    mute, set by the brain view and off at launch. `partials` maps the open utterances to their
    partial text and `closed` holds the utterances a final closed. `clause` is the clause written
    in text mode. `workers` holds the latest event of every task of the session. `recalled`
    holds the memory ids injected into the last turn at `recall_ts`; `beat_ts` is the time of
    the last heartbeat tick. `pulses` maps a function to the time an event last entered it.
    `spent_today` is the pulled spend of the day. `closing` is set while Jarvis shuts down; the
    passes from index `closing_from` on finished during the shutdown.
    """

    turn_state: TurnState = "idle"
    wave: list[float] = Field(default_factory=lambda: [0.0] * WAVE_LENGTH)
    heard: bool = False
    muted: bool = False
    user_muted: bool = False
    partials: dict[str, str] = {}
    closed: set[str] = set()
    clause: str | None = None
    turns: int = 0
    latency_ms: float | None = None
    end_mode: EndOfTurnMode | None = None
    bridge_text: str | None = None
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
