from typing import Any, Literal

from pydantic import BaseModel

from jarvis.contracts.literals import EndOfTurnMode, EotMode


class PauseRecord(BaseModel):
    """One user pause and the end-of-turn ticks that decided it.

    Each tick holds that tick's features, `p_audio`, `p_end`, `silence_ms`, `required_ms`, raw
    tokens and action. `censored` marks a committed pause whose answer played its first sample
    within `resume_window_ms` after the commit.
    """

    pause_id: str
    conversation_id: str
    turn_id: str | None
    started_ts: float
    ended_ts: float
    verdict: Literal["commit", "resume"]
    end_of_turn_mode: EndOfTurnMode | None
    ticks: list[dict[str, Any]]
    outcome: Literal["committed", "user_resumed", "committed_then_resumed"]
    mode: EotMode = "normal"
    rule_version: str = "fusion-1"
    audio_path: str | None = None
    censored: bool = False
