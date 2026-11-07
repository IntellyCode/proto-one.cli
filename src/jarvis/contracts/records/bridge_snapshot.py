from pydantic import BaseModel

from jarvis.contracts.literals import Activity, Gaze
from jarvis.contracts.records.turn_record import TurnRecord


class BridgeSnapshot(BaseModel):
    """The context a bridge prefetch phrases from.

    `last_turns` holds at most 2 turns and `memory_hint` at most 300 tokens.
    """

    partial_text: str
    partial_ts: float
    last_turns: list[TurnRecord]
    gaze: Gaze | None
    activity: Activity | None
    memory_hint: str
