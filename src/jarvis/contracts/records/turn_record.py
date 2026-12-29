from pydantic import BaseModel

from jarvis.contracts.literals import (
    Channel,
    EndOfTurnMode,
    Speaker,
    TurnSource,
)
from jarvis.contracts.records.correction import Correction


class TurnRecord(BaseModel):
    """One spoken or typed turn of a conversation, as stored in the `turns` table.

    `raw_text` is the Parakeet text before lexicon correction; `corrections` are stored in
    `corrections`.

    `off_record` marks a turn spoken off the record, or a user turn System 1 answered with
    `<|nothing|>`; memory leaves it out.

    `source` says what produced the turn: `owner` for a user turn, `system1` for a reply,
    `interjection` or `agent_report` for the turn Jarvis starts. `opener_text` is the reflex
    opener's words at the start of an assistant turn, None when no opener played.
    """

    turn_id: str
    conversation_id: str
    speaker: Speaker
    source: TurnSource
    channel: Channel
    t_start: float
    t_end: float
    text: str
    was_interrupted: bool = False
    interrupted_at_fraction: float | None = None
    latency_to_first_audio_ms: float | None = None
    stt_mean_confidence: float | None = None
    end_of_turn_mode: EndOfTurnMode | None = None
    created_ts: float
    utterance_id: str | None = None
    raw_text: str | None = None
    corrections: list[Correction] = []
    off_record: bool = False
    opener_text: str | None = None
