from pydantic import BaseModel


class TurnContext(BaseModel):
    """The context lines of one responder turn and the memory ids it injects."""

    text: str
    injected_ids: list[str]
