from datetime import date

from pydantic import BaseModel

from jarvis.contracts import TaskMessage, WorkerTaskRecord


class TaskCase(BaseModel):
    """One finished task the skill pass reads, with what was said about it.

    `messages` are the messages the owner and System 1 sent the task after its brief, oldest
    first; `owner_words` are the owner's kept turns of its conversation from the task's start to
    half an hour after its finish, oldest first; `day` is the local date the task started;
    `started_words` is the text of the owner's turn that started the task, empty when the turn
    is missing or belongs to another speaker.
    """

    record: WorkerTaskRecord
    messages: list[TaskMessage]
    owner_words: list[str]
    day: date
    started_words: str = ""

    def runs_under(self, slug: str) -> bool:
        """Returns whether the task ran under the learned skill `slug`.

        The slug stands in `skills`, or equals the `worker_type` of a record from before skills.
        """
        return slug in self.record.skills or self.record.worker_type == slug

    def runs_under_any(self, slugs: list[str]) -> bool:
        """Returns whether the task ran under any of the learned skills `slugs`."""
        return any(self.runs_under(slug) for slug in slugs)
