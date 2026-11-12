from pydantic import BaseModel

from jarvis.contracts.literals import ThoughtFate, ThoughtLevel


class Thought(BaseModel):
    """A thought System 2 passes to System 1 through `pass_thought`.

    `thought_id` is `R` followed by a new id. A `second` thought names outside `grounds`; a
    `background` thought leaves `grounds` unset. `as_of_turn_id` is the latest assistant turn
    System 2 had read when it passed the thought. `fate` starts at `queued`.
    """

    thought_id: str
    conversation_id: str
    level: ThoughtLevel
    text: str
    grounds: str | None
    as_of_turn_id: str
    fate: ThoughtFate
    created_ts: float
