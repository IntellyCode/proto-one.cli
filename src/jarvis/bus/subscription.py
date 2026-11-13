import asyncio
import time
from collections.abc import AsyncIterator, Callable

from loguru import logger

from jarvis.contracts.events.event import Event


class Subscription:
    """A bounded queue of the events matching `types`, iterated asynchronously.

    A full queue drops its oldest event and logs one warning per minute. Closing the
    subscription detaches it from the bus; iteration ends once the queued events are consumed.
    """

    def __init__(
        self,
        types: tuple[type[Event], ...],
        queue_size: int,
        on_close: Callable[["Subscription"], None],
    ) -> None:
        self.types = types
        self._queue: asyncio.Queue[Event] = asyncio.Queue(queue_size)
        self._on_close = on_close
        self._last_warning_ts = -60.0
        self._closed = False

    def put(self, event: Event) -> None:
        """Enqueues `event`, dropping the oldest queued event when the queue is full."""
        if self._queue.full():
            self._queue.get_nowait()
            now = time.monotonic()
            if now - self._last_warning_ts >= 60.0:
                self._last_warning_ts = now
                names = ", ".join(t.__name__ for t in self.types)
                logger.warning("Subscription to {} is full; dropping oldest events", names)
        self._queue.put_nowait(event)

    async def __aiter__(self) -> AsyncIterator[Event]:
        while True:
            try:
                yield await self._queue.get()
            except asyncio.QueueShutDown:
                return

    def close(self) -> None:
        """Detaches the subscription from the bus and ends iteration after the queued events.

        A second call finds it closed.
        """
        if self._closed:
            return
        self._closed = True
        self._on_close(self)
        self._queue.shutdown()
