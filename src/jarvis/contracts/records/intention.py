from pydantic import BaseModel

from jarvis.contracts.literals import IntentionStatus


class Intention(BaseModel):
    """Something Jarvis means to say or do later; `due_ts` is its clock time, None without one."""

    intention_id: str
    text: str
    due_ts: float | None
    status: IntentionStatus
    created_ts: float
    done_ts: float | None = None
