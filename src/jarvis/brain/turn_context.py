from pydantic import BaseModel

from jarvis.contracts import Thought


class TurnContext(BaseModel):
    """The context lines of one responder turn, the ids it injects and the thoughts it takes.

    `said_ids` are the assistant turn ids whose `[Said aloud]` lines the context carries.
    """

    text: str
    injected_ids: list[str]
    thoughts: list[Thought] = []
    said_ids: list[str] = []
