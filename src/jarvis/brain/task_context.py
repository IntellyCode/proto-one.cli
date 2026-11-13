from pathlib import Path

from pydantic import BaseModel

from jarvis.contracts import IdentityBand


class TaskContext(BaseModel):
    """The system-prompt file and user prompt of one worker task, and the memory ids they inject.

    `present` holds the identity bands of the turn that started the task, by person id, which
    the task's recall reads.
    """

    system_prompt_path: Path
    prompt: str
    injected_ids: list[str]
    present: dict[str, IdentityBand]
