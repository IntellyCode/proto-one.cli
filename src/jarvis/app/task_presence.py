import time
from collections.abc import Callable

from jarvis.brain.approval_gate import CURRENT
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.memory.task_store import TaskStore

ABSENT = (
    "the owner's latest words in the open conversation of this task are older than the limit, "
    "missing or in another voice"
)


class TaskPresence:
    """Tells why the owner is absent for the task whose tool call is running.

    The owner is present when the task's conversation is the open conversation and his latest
    words there ended within `within_s` seconds of `clock()`; `owner` answers for the turn, `tasks`
    holds the record, and `conversation` returns the open conversation's id, or None between
    conversations. `absence` answers for the task a call runs as, through `ApprovalGate.bind` or
    `ApprovalGate.call_as`: an empty string while the owner is present, else `ABSENT`.
    """

    def __init__(
        self,
        owner: OwnerTurn,
        tasks: TaskStore,
        conversation: Callable[[], str | None],
        within_s: float,
        clock: Callable[[], float] = time.time,
    ):
        self._owner = owner
        self._tasks = tasks
        self._conversation = conversation
        self._within_s = within_s
        self._clock = clock

    async def absence(self) -> str:
        """Returns an empty string while the owner is present, else `ABSENT`."""
        task_id, _ = CURRENT.get()
        record = await self._tasks.get(task_id)
        if (
            record is None
            or record.conversation_id is None
            or record.conversation_id != self._conversation()
            or not await self._owner.present(record.conversation_id, self._within_s, self._clock())
        ):
            return ABSENT
        return ""
