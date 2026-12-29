from pathlib import Path

from pydantic import BaseModel


class SessionPrompt(BaseModel):
    """The system-prompt file of one responder session.

    `summary` and `carried` are the summary of the conversation and the carried lines the prompt
    holds.
    """

    path: Path
    summary: str | None = None
    carried: list[str] = []
