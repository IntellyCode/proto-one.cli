from jarvis.contracts import TaskMessage
from jarvis.memory.database import Database
from jarvis.memory.task_message_log import TaskMessageLog


async def test_for_task_returns_the_messages_with_their_senders_in_arrival_order(
    database: Database,
):
    log = TaskMessageLog(database)
    await log.append("K-1", 1_000.0, "owner", "Keep it short.")
    await log.append("K-2", 1_000.5, "quick", "Check the second file.")
    await log.append("K-1", 1_001.0, "quick", "The owner wants a link.")
    assert await log.for_task("K-1") == [
        TaskMessage(sender="owner", text="Keep it short."),
        TaskMessage(sender="quick", text="The owner wants a link."),
    ]
