from pydantic import BaseModel


class TurnContext(BaseModel):
    """The context lines of one responder turn.

    `previous_line` is the stored text of the conversation's last assistant turn before this turn,
    or None when the conversation has none.
    """

    text: str
    previous_line: str | None = None
