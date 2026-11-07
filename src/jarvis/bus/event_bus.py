import asyncio

from jarvis.bus.subscription import Subscription
from jarvis.contracts.events.event import Event


class EventBus:
    """In-process typed event bus on one asyncio loop.

    Each subscription receives, in publish order, every event that is an instance of one of its
    subscribed types.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, queue_size: int = 256):
        self._loop = loop
        self._queue_size = queue_size
        self._subscriptions: list[Subscription] = []

    def publish(self, event: Event) -> None:
        """Delivers `event` to every matching subscription; runs on the loop thread."""
        for subscription in self._subscriptions:
            if isinstance(event, subscription.types):
                subscription.put(event)

    def publish_threadsafe(self, event: Event) -> None:
        """Schedules `publish(event)` on the loop; callable from any thread."""
        self._loop.call_soon_threadsafe(self.publish, event)

    def subscribe(self, *types: type[Event], queue_size: int | None = None) -> Subscription:
        """Returns a subscription to `types`, bounded by `queue_size` or the bus default."""
        size = self._queue_size if queue_size is None else queue_size
        subscription = Subscription(types, size, self._subscriptions.remove)
        self._subscriptions.append(subscription)
        return subscription
