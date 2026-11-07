from pathlib import Path

from pydantic import BaseModel


class TaskContext(BaseModel):
    """The system-prompt file and user prompt of one worker task, and the memory ids they inject."""

    system_prompt_path: Path
    prompt: str
    injected_ids: list[str]
