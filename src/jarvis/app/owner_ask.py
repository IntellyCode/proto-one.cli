from collections.abc import Callable

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.memory.task_store import TaskStore
from jarvis.memory.turn_log import TurnLog


class OwnerAsk:
    """Tells whether the owner has spoken to a task since a moment.

    The owner has spoken when the task is one he started, a conversation is open, and the latest
    user turn belongs to the open conversation, is the owner's own and starts after both `since`
    and the task's creation. `conversation` returns the id of the open conversation, or None
    between conversations. The check settles the order of the owner's turn and the save; the
    model reads the turn's meaning under the owner's rule in its prompt.
    """

    def __init__(
        self,
        turns: TurnLog,
        owner: OwnerTurn,
        tasks: TaskStore,
        conversation: Callable[[], str | None],
    ):
        self._turns = turns
        self._owner = owner
        self._tasks = tasks
        self._conversation = conversation

    async def holds(self, task_id: str, since: float) -> bool:
        """Returns whether the owner's latest turn in the open conversation follows `since`.

        `since` is the later of the task's latest show and its latest saved artifact; the turn
        also starts after the task's creation.
        """
        record = await self._tasks.get(task_id)
        conversation = self._conversation()
        if record is None or not record.owner_started or conversation is None:
            return False
        turn = await self._turns.last_user_turn()
        return (
            turn is not None
            and turn.conversation_id == conversation
            and turn.t_start > max(since, record.created_ts)
            and await self._owner.holds(turn.turn_id)
        )
