from jarvis.contracts.literals import TaskStatus
from jarvis.contracts.records.task_request import TaskRequest


class WorkerTaskRecord(TaskRequest):
    """A task request with its lifecycle and result, as stored in the `worker_tasks` table.

    `core` is the display name of a running task ("Core 1"); the table leaves it out.
    """

    status: TaskStatus
    started_ts: float | None
    finished_ts: float | None
    speech: str | None
    detail: str | None
    sources: list[str]
    cost_usd: float | None
    error: str | None
    injected_ids: list[str]
    gisted_ts: float | None = None
    core: str | None = None
