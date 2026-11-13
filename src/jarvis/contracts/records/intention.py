from typing import Literal

from pydantic import BaseModel

from jarvis.contracts.literals import IntentionStatus


class Intention(BaseModel):
    """Something Jarvis means to say or check later, on the clock, on a cue, or both.

    `due_ts` is the clock time and `cue` the words that trigger it; `turn_id` is the turn that
    carried it out. `task_id` is the worker task that answers a night question. A `curiosity`
    intention holds a subject, a topic or a folder, that the heartbeat's own reading follows while
    it stays open.
    """

    intention_id: str
    kind: Literal["say", "check", "night", "curiosity"] = "say"
    text: str
    trigger: Literal["clock", "cue", "both", "night", "curiosity"]
    due_ts: float | None
    cue: str | None
    status: IntentionStatus
    created_ts: float
    done_ts: float | None = None
    turn_id: str | None = None
    task_id: str | None = None
