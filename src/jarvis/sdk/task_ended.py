from typing import Literal

from pydantic import BaseModel


class TaskEnded(BaseModel):
    """A background task of the session ended, as the CLI's task notification reports it.

    `summary` holds the task's report and `during_query` whether it ended while a query of the
    host was in flight, which then carries the report inside its own turn.
    """

    task_id: str
    status: Literal["completed", "failed", "stopped", "killed"]
    summary: str
    during_query: bool
