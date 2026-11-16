from typing import Protocol

from jarvis.contracts.literals import Effort, TaskMessageSender, WorkerModel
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

    def companions(self) -> list[WorkerTaskRecord]:
        """Returns the living persistent tasks of this run, oldest first.

        A living task is queued, running or waiting.
        """
        ...

    def open_finished(self) -> list[WorkerTaskRecord]:
        """Returns the done tasks of this run whose session stays open, oldest first."""
        ...

    async def cancel(self, task_id: str) -> bool:
        """Cancels the task and returns whether it was still active."""
        ...

    async def message(
        self, task_id: str, text: str, sender: TaskMessageSender | None = None
    ) -> str:
        """Sends `text` to the task and returns the line the caller reads.

        `sender` names who sent it, for the task's message log.
        """
        ...

    async def answer(
        self, task_id: str, answer: str, sender: TaskMessageSender | None = None
    ) -> bool:
        """Answers the task's oldest open question; returns whether one was open.

        `sender` names who sent it, for the task's message log.
        """
        ...

    async def get(self, task_id: str) -> WorkerTaskRecord | None:
        """Returns the latest record of the task, from this run or an earlier one."""
        ...

    async def release(self, task_id: str) -> None:
        """Marks the held result of the task delivered."""
        ...

    async def relaunch(
        self,
        task_id: str,
        effort: Effort | None,
        model: WorkerModel | None,
        note: str | None,
        writes: list[str] | None = None,
        sender: TaskMessageSender | None = None,
    ) -> str:
        """Starts the task again at a new effort or model, resuming its session.

        Returns the line the caller reads. `writes`, when given, becomes the task's write
        folders, and the returned line names them. `sender` names who sent it, for the task's
        message log.
        """
        ...
