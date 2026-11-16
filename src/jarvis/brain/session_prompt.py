from pathlib import Path

from pydantic import BaseModel


class SessionPrompt(BaseModel):
    """The system-prompt file of one responder session and the memory ids it injects.

    `injected_ids` are the ids the file itself carries. `recalled` grows with the ids each turn
    of the session injects, so a memory enters the session at most once. `opened_ts` is when the
    prompt was written: the session holds the spoken words of every assistant turn that started
    before it, through its summary, carried lines and catch-up lines. `said` grows with the
    assistant turn ids whose `[Said aloud]` lines a turn of the session carried, so each later
    spoken line enters the session once.
    """

    path: Path
    injected_ids: list[str]
    opened_ts: float
    recalled: set[str] = set()
    said: set[str] = set()
