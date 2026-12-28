from pydantic import BaseModel

from jarvis.contracts import HandoverState


class ReloadState(BaseModel):
    """The live state a reload carries into the next process.

    `conversation_id` is None when no conversation is open, `mind` the responder's history,
    `muted` the microphone gate, `typed` the typed-mode flag and `requester_turn_id` the turn that
    asked for the reload. `by_mind` marks a reload asked for by System 1's `reload` tool, and
    `off_record` a conversation inside an off-the-record span.
    """

    saved_ts: float
    conversation_id: str | None
    started_ts: float
    last_ts: float
    mind: HandoverState
    muted: bool
    typed: bool = False
    requester_turn_id: str | None = None
    by_mind: bool = False
    off_record: bool = False
