import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator, Callable

from loguru import logger

from jarvis.contracts.events.event import Event


class Subscription:
    """A bounded store of the events matching `types`, iterated asynchronously in arrival order.

    At the bound, a new event replaces the oldest held lossy event; a lossy event meeting a store
    of control events is dropped; a control event meeting a store of control events is held past
    the bound. Either case logs one warning per minute. Closing the subscription detaches it from
    the bus; iteration ends once the held events are consumed.
    """

    def __init__(
        self,
        types: tuple[type[Event], ...],
        queue_size: int,
        on_close: Callable[["Subscription"], None],
    ) -> None:
        self.types = types
        self._bound = queue_size
        self._events: deque[Event] = deque()
        self._lossy_held = 0
        self._ready = asyncio.Event()
        self._on_close = on_close
        self._last_warning_ts = -60.0
        self._closed = False

    def put(self, event: Event) -> None:
        """Holds `event`; at the bound, the oldest held lossy event or a lossy `event` drops."""
        if len(self._events) >= self._bound:
            names = ", ".join(t.__name__ for t in self.types)
            if self._lossy_held:
                self._drop_oldest_lossy()
                self._warn("Subscription to {} is full; dropping oldest events", names)
            elif event.lossy:
                self._warn("Subscription to {} is full; dropping oldest events", names)
                return
            else:
                past = len(self._events) + 1 - self._bound
                self._warn(
                    "Subscription to {} holds {} events past its bound of {}",
                    names,
                    past,
                    self._bound,
                )
        self._events.append(event)
        self._lossy_held += event.lossy
        self._ready.set()

    async def __aiter__(self) -> AsyncIterator[Event]:
        while True:
            if self._events:
                event = self._events.popleft()
                self._lossy_held -= event.lossy
                yield event
            elif self._closed:
                return
            else:
                self._ready.clear()
                await self._ready.wait()

    def close(self) -> None:
        """Detaches the subscription from the bus and ends iteration after the held events.

        A second call finds it closed.
        """
        if self._closed:
            return
        self._closed = True
        self._on_close(self)
        self._ready.set()

    def _drop_oldest_lossy(self) -> None:
        for index, held in enumerate(self._events):
            if held.lossy:
                del self._events[index]
                self._lossy_held -= 1
                return

    def _warn(self, message: str, *args: object) -> None:
        now = time.monotonic()
        if now - self._last_warning_ts >= 60.0:
            self._last_warning_ts = now
            logger.warning(message, *args)
