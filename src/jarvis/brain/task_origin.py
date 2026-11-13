from pydantic import BaseModel


class TaskOrigin(BaseModel):
    """Where a task request comes from.

    The conversation, the turn the task records as its origin, and the user turn whose speaker
    counts as the requester.
    """

    conversation_id: str | None
    origin_turn_id: str | None
    requester_turn_id: str | None
