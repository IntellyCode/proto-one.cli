import asyncio
from collections.abc import Callable
from typing import Any

from loguru import logger

from jarvis.bus.subscription import Subscription
from jarvis.contracts.events.event import Event


class EventBus:
    """In-process typed event bus on one asyncio loop.

    Each subscription receives, in publish order, every event that is an instance of one of its
    subscribed types. A full subscription drops its oldest lossy event (telemetry) and holds every
    control event.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, queue_size: int = 256) -> None:
        self._loop = loop
        self._queue_size = queue_size
        self._subscriptions: list[Subscription] = []

    def publish(self, event: Event) -> None:
        """Delivers `event` to every matching subscription; runs on the loop thread."""
        for subscription in self._subscriptions:
            if isinstance(event, subscription.types):
                subscription.put(event)

    def call_soon(self, callback: Callable[..., None], *args: Any) -> None:
        """Schedules `callback(*args)` on the loop; callable from any thread.

        A call scheduled after the loop closes is dropped.
        """
        try:
            self._loop.call_soon_threadsafe(callback, *args)
        except RuntimeError:
            logger.debug("Call to {} dropped: the loop is closed", callback.__qualname__)

    def publish_threadsafe(self, event: Event) -> None:
        """Schedules `publish(event)` on the loop; callable from any thread.

        An event published after the loop closes is dropped.
        """
        self.call_soon(self.publish, event)

    def subscribe(self, *types: type[Event], queue_size: int | None = None) -> Subscription:
        """Returns a subscription to `types`, bounded by `queue_size` or the bus default."""
        size = self._queue_size if queue_size is None else queue_size
        subscription = Subscription(types, size, self._subscriptions.remove)
        self._subscriptions.append(subscription)
        return subscription
