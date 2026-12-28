from pydantic import BaseModel

from jarvis.contracts import HandoverState, Heard


class ReloadState(BaseModel):
    """The live state a reload carries into the next process.

    `conversation_id`, `started_ts` and `last_ts` identify the open conversation, with
    `conversation_id` None when none is open. `mind` is the carried history of the responder,
    `muted` is the microphone gate, `typed` is the typed-mode flag, and `requester_turn_id` is
    the turn that asked for the reload, with `requester_heard` its runs. `by_mind` is True when
    System 1's `reload` tool asked for the reload and False for a keyboard reload. `off_record`
    is True when `conversation_id` is inside an off-the-record span.
    """

    saved_ts: float
    conversation_id: str | None
    started_ts: float
    last_ts: float
    mind: HandoverState
    muted: bool
    typed: bool = False
    requester_turn_id: str | None = None
    requester_heard: Heard | None = None
    by_mind: bool = False
    off_record: bool = False
