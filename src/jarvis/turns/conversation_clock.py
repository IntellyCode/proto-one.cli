import asyncio
import time
from collections.abc import Awaitable, Callable

from jarvis.bus import EventBus
from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import ConversationEnded, ConversationStarted
from jarvis.ids import new_id
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.turn_log import TurnLog


class ConversationClock:
    """Conversation boundaries.

    A touch opens a conversation when none is open, stores it and publishes
    `ConversationStarted`. `run()` ends the conversation `conversation_idle_s` after its last
    touch: it stores the end time and turn count and publishes `ConversationEnded`. Time comes
    from `now` and waits from `sleep`.
    """

    def __init__(
        self,
        config: TurnsConfig,
        bus: EventBus,
        conversations: ConversationStore,
        turns: TurnLog,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._idle_s = config.conversation_idle_s
        self._bus = bus
        self._conversations = conversations
        self._turns = turns
        self._now = now
        self._sleep = sleep
        self._conversation_id: str | None = None
        self._started_ts = 0.0
        self._last_ts = 0.0
        self._open = asyncio.Event()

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
            self._open.set()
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
        """Continues the stored conversation `conversation_id` and publishes `ConversationStarted`.

        The idle wait counts from `last_ts`.
        """
        self._conversation_id = conversation_id
        self._started_ts = started_ts
        self._last_ts = last_ts
        self._open.set()
        self._bus.publish(ConversationStarted(ts=self._now(), conversation_id=conversation_id))

    async def run(self):
        """Ends each conversation once `conversation_idle_s` has passed since its last touch."""
        while True:
            await self._open.wait()
            remaining = self._last_ts + self._idle_s - self._now()
            if remaining > 0:
                await self._sleep(remaining)
            else:
                await self.end()

    async def end(self):
        """Ends the open conversation at its last touch; does nothing between conversations."""
        conversation_id = self._conversation_id
        if conversation_id is None:
            return
        started_ts, ended_ts = self._started_ts, self._last_ts
        self._conversation_id = None
        self._open.clear()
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
