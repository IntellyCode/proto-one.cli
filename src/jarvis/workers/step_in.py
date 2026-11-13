from pathlib import Path

from pydantic import BaseModel


class StepIn(BaseModel):
    """What the owner's `claude --resume` of a worker needs."""

    task_id: str
    session_id: str
    cwd: Path
    settings: Path
    core: str | None
    tools: list[str]
    allowed: list[str]
    add_dirs: list[Path]
    trusted: bool
    mode: str
