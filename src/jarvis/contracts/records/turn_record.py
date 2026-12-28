from pydantic import BaseModel

from jarvis.contracts.literals import (
    BridgeSource,
    Channel,
    EndOfTurnMode,
    HumourType,
    Speaker,
    TurnSource,
)
from jarvis.contracts.records.correction import Correction


class TurnRecord(BaseModel):
    """One spoken or typed turn of a conversation, as stored in the `turns` table.

    `raw_text` is the Parakeet text before lexicon correction; `corrections` are stored in
    `lexicon_events`. `humour_types` are the responder's tagged humour attempts in an assistant
    turn, stored in `humour_attempts`; `humour_clause_indices` gives the spoken clause that
    carries each attempt, in the same order.

    An interrupted assistant turn carries the clause that playback cut: its position
    `interrupted_clause_index`, counting from zero among the utterance's clauses, and its text
    `interrupted_clause_text`.

    `person_id` is the person who spoke a user turn; `addressee_id` is the person an assistant
    turn answers. `off_record` marks a turn spoken off the record, or a user turn System 1 answered
    with `<|nothing|>`; memory, lessons and character passes leave it out.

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
    interrupted_at_fraction: float | None
    interrupted_clause_index: int | None = None
    interrupted_clause_text: str | None = None
    latency_to_first_audio_ms: float | None
    stt_mean_confidence: float | None
    end_of_turn_mode: EndOfTurnMode | None
    bridge_source: BridgeSource | None
    bridge_text: str | None
    task_id: str | None
    user_valence: float | None
    user_arousal: float | None
    affect_conf: float | None
    injected_ids: list[str] = []
    created_ts: float
    utterance_id: str | None = None
    raw_text: str | None = None
    corrections: list[Correction] = []
    humour_types: list[HumourType] = []
    humour_clause_indices: list[int] = []
    person_id: str | None = None
    addressee_id: str | None = None
    off_record: bool = False
    opener_text: str | None = None
