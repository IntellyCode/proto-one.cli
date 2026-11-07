from pathlib import Path

from pydantic import BaseModel


class SessionPrompt(BaseModel):
    """The system-prompt file of one responder session and the memory ids it injects."""

    path: Path
    injected_ids: list[str]
