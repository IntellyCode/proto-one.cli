from pathlib import Path

from pydantic import BaseModel


class SessionPrompt(BaseModel):
    """The system-prompt file of one responder session.

    `opened_ts` is when the prompt was written: the session holds the spoken words of every
    assistant turn that started before it, through its summary, carried lines and catch-up
    lines. `said` grows with the assistant turn ids whose `[Said aloud]` lines a turn of the
    session carried, so each later spoken line enters the session once. `summary` and `carried`
    are the summary and the carried lines the prompt holds.
    """

    path: Path
    opened_ts: float
    said: set[str] = set()
    summary: str | None = None
    carried: list[str] = []
