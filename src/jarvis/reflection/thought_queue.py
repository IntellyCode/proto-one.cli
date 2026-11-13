import time
from collections.abc import Awaitable, Callable
from typing import Any

from jarvis.bus import EventBus
from jarvis.contracts import Thought, ThoughtFate, ThoughtPassed
from jarvis.memory.thought_repository import ThoughtStore


class ThoughtQueue:
    """The thoughts System 2 passed and System 1 has yet to take; implements `ThoughtPort`.

    `add` stores a thought and queues it; a `second` thought also publishes `ThoughtPassed`. `take`
    hands System 1 every queued thought of a conversation, oldest first; `put_back` returns
    thoughts to the front of the queue. `take_second` hands over one queued `second` thought and
    leaves its fate to the caller. `resolve` writes a fate and the turn that voiced it to the
    store, and `expire` writes `expired` for every thought still queued at the end of a
    conversation; an expired `background` thought waits on the shelf through `wait`.
    """

    def __init__(
        self,
        store: ThoughtStore,
        bus: EventBus,
        wait: Callable[..., Awaitable[Any]] | None = None,
    ):
        self._store = store
        self._bus = bus
        self._wait = wait
        self._queued: list[Thought] = []
        self._passed: dict[str, Thought] = {}

    @property
    def queued(self) -> list[Thought]:
        """Returns the queued thoughts, oldest first."""
        return list(self._queued)

    def restore(self, thoughts: list[Thought]):
        """Sets the queued thoughts, oldest first."""
        self._queued = list(thoughts)
        self._passed.update((thought.thought_id, thought) for thought in thoughts)

    async def add(self, thought: Thought):
        """Stores `thought` and queues it."""
        await self._store.add(thought)
        self._queued.append(thought)
        self._passed[thought.thought_id] = thought
        if thought.level == "second":
            self._bus.publish(ThoughtPassed(ts=time.time(), thought=thought))

    def take(self, conversation_id: str) -> list[Thought]:
        """Returns every queued thought of the conversation, oldest first, and removes them.

        Publishes nothing.
        """
        taken = [t for t in self._queued if t.conversation_id == conversation_id]
        self._queued = [t for t in self._queued if t.conversation_id != conversation_id]
        return taken

    def put_back(self, thoughts: list[Thought]):
        """Returns `thoughts` to the front of the queue, oldest first.

        A `second` thought among them is published again as `ThoughtPassed`.
        """
        self._queued = [*thoughts, *self._queued]
        for thought in thoughts:
            self._passed[thought.thought_id] = thought
            if thought.level == "second":
                self._bus.publish(ThoughtPassed(ts=time.time(), thought=thought))

    def take_second(self, thought_id: str) -> Thought | None:
        """Returns the queued `second` thought `thought_id` and removes it; None when absent."""
        for thought in self._queued:
            if thought.thought_id == thought_id and thought.level == "second":
                self._queued.remove(thought)
                return thought
        return None

    async def resolve(
        self, thought_id: str, fate: ThoughtFate, turn_id: str | None = None
    ) -> Thought | None:
        """Writes `fate` and `turn_id` for the thought and returns it.

        The thought is returned when this queue passed it in the current conversation.
        """
        await self._store.set_fate(thought_id, fate, time.time(), turn_id)
        return self._passed.get(thought_id)

    async def expire(self, conversation_id: str):
        """Writes `expired` for the queued thoughts of the conversation and forgets them all."""
        expired = [t for t in self._queued if t.conversation_id == conversation_id]
        self._queued = [t for t in self._queued if t.conversation_id != conversation_id]
        for thought in expired:
            await self._store.set_fate(thought.thought_id, "expired", time.time())
            if thought.level == "background" and self._wait is not None:
                await self._wait(
                    "thought", thought.thought_id, thought.text, thought.as_of_turn_id
                )
        self._passed.clear()
