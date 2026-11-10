from pathlib import Path

from pydantic import BaseModel


class SessionPrompt(BaseModel):
    """The system-prompt file of one responder session and the memory ids it injects.

    `injected_ids` are the ids the file itself carries. `recalled` grows with the ids each turn
    of the session injects, so a memory enters the session at most once.
    """

    path: Path
    injected_ids: list[str]
    recalled: set[str] = set()
