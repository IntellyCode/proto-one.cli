from pydantic import BaseModel


class TurnContext(BaseModel):
    """The context lines of one responder turn.

    `said_ids` are the assistant turn ids whose `[Said aloud]` lines the context carries.
    """

    text: str
    said_ids: list[str] = []
