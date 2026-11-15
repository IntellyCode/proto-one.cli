from jarvis.contracts import TaskMessage, TaskMessageSender
from jarvis.memory.database import Database


class TaskMessageLog:
    """The `task_messages` table: the messages a background task received after its brief.

    Each row names its sender, and the rows arrive in arrival order.
    """

    def __init__(self, database: Database):
        self._database = database

    async def append(self, task_id: str, ts: float, sender: TaskMessageSender, text: str):
        """Stores one message from `sender` to the task with `task_id`, received at `ts`."""
        await self._database.run(
            lambda connection: connection.execute(
                "INSERT INTO task_messages (task_id, ts, sender, text) VALUES (?, ?, ?, ?)",
                (task_id, ts, sender, text),
            )
        )

    async def for_task(self, task_id: str) -> list[TaskMessage]:
        """Returns the task's messages with their senders, in arrival order."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT sender, text FROM task_messages WHERE task_id = ? ORDER BY ts, rowid",
                (task_id,),
            ).fetchall()
        )
        return [TaskMessage(sender=row["sender"], text=row["text"]) for row in rows]
