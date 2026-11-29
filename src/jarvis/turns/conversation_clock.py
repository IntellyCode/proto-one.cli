import time
from collections.abc import Callable

from jarvis.bus import EventBus
from jarvis.contracts import ConversationEnded, ConversationStarted, SessionHandedOver
from jarvis.ids import new_id
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.turn_log import TurnLog


class ConversationClock:
    """Conversation boundaries.

    A touch opens a conversation when none is open, stores it and publishes
    `ConversationStarted`. `run()` ends the conversation at each handover of System 1's session:
    `end()` stores the end time and turn count and publishes `ConversationEnded`, and `end()` also
    runs at shutdown. Time comes from `now`.
    """

    def __init__(
        self,
        bus: EventBus,
        conversations: ConversationStore,
        turns: TurnLog,
        now: Callable[[], float] = time.time,
    ):
        self._bus = bus
        self._conversations = conversations
        self._turns = turns
        self._now = now
        self._conversation_id: str | None = None
        self._started_ts = 0.0
        self._last_ts = 0.0

    @property
    def conversation_id(self) -> str | None:
        """The id of the open conversation, or None between conversations."""
        return self._conversation_id

    async def touch(self, now: float) -> str:
        """Marks activity at `now` and returns the open conversation id, opening one if needed."""
        if self._conversation_id is None:
            self._conversation_id = new_id("C")
            self._started_ts = now
            self._last_ts = now
            await self._conversations.open(self._conversation_id, now)
            self._bus.publish(ConversationStarted(ts=now, conversation_id=self._conversation_id))
        self._last_ts = max(self._last_ts, now)
        return self._conversation_id

    @property
    def started_ts(self) -> float:
        """The start time of the open conversation."""
        return self._started_ts

    @property
    def last_ts(self) -> float:
        """The time of the open conversation's last touch."""
        return self._last_ts

    def resume(self, conversation_id: str, started_ts: float, last_ts: float):
        """Continues the stored conversation `conversation_id`; publishes `ConversationStarted`."""
        self._conversation_id = conversation_id
        self._started_ts = started_ts
        self._last_ts = last_ts
        self._bus.publish(ConversationStarted(ts=self._now(), conversation_id=conversation_id))

    async def run(self):
        """Ends the open conversation at each `SessionHandedOver`."""
        subscription = self._bus.subscribe(SessionHandedOver)
        try:
            async for _ in subscription:
                await self.end()
        finally:
            subscription.close()

    async def end(self):
        """Ends the open conversation at its last touch; does nothing between conversations."""
        conversation_id = self._conversation_id
        if conversation_id is None:
            return
        started_ts, ended_ts = self._started_ts, self._last_ts
        self._conversation_id = None
        n_turns = len(await self._turns.conversation(conversation_id))
        await self._conversations.close(conversation_id, ended_ts, n_turns)
        self._bus.publish(
            ConversationEnded(
                ts=self._now(),
                conversation_id=conversation_id,
                started_ts=started_ts,
                ended_ts=ended_ts,
                n_turns=n_turns,
            )
        )
