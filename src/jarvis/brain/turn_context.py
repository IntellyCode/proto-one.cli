from pydantic import BaseModel


class TurnContext(BaseModel):
    """The context lines of one responder turn.

    `said_ids` are the assistant turn ids whose `[Said aloud]` lines the context carries.
    `previous_line` is the stored text of the conversation's last assistant turn before this turn,
    or None when the conversation has none.
    """

    text: str
    said_ids: list[str] = []
    previous_line: str | None = None
