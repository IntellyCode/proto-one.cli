from pydantic import BaseModel


class TurnContext(BaseModel):
    """The `<jarvis-context>` block of one responder turn and the memory ids it injects."""

    text: str
    injected_ids: list[str]
