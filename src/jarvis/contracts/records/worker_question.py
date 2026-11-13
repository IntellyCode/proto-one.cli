from pydantic import BaseModel


class WorkerQuestion(BaseModel):
    """A question a running task asked; `core` is the task's display name."""

    question_id: str
    task_id: str
    core: str | None
    text: str
    asked_ts: float
