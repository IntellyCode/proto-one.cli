from typing import Protocol

from jarvis.contracts.records.task_request import TaskRequest
from jarvis.contracts.records.worker_task_record import WorkerTaskRecord


class TaskPort(Protocol):
    """Submission and control of background worker tasks."""

    async def submit(self, request: TaskRequest) -> WorkerTaskRecord:
        """Queues `request` and returns its task record."""
        ...

    def running(self) -> list[WorkerTaskRecord]:
        """Returns the records of queued and running tasks."""
        ...

    def all(self) -> list[WorkerTaskRecord]:
        """Returns the records of every task accepted this run, queued, running and ended."""
        ...

    async def cancel(self, task_id: str) -> bool:
        """Cancels the task and returns whether it was still active."""
        ...
