from pydantic import BaseModel

from jarvis.contracts import Thought


class TurnContext(BaseModel):
    """The context lines of one responder turn, the ids it injects and the thoughts it takes."""

    text: str
    injected_ids: list[str]
    thoughts: list[Thought] = []
