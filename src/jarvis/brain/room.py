import asyncio

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.contracts import PlaybackChanged, SpeechAbandoned, SpeechStarted, SpeechStopped


class Room:
    """Whether anyone speaks in the room.

    `quiet()` is true from the start and after each `SpeechStopped` or `SpeechAbandoned`, and
    false from each `SpeechStarted` until the next of those or the next time Jarvis's audio
    starts to play. `start()` follows the bus and `close()` stops following.
    """

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._speaking = False
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Starts following the speech events of the bus."""
        subscription = self._bus.subscribe(
            SpeechStarted, SpeechStopped, SpeechAbandoned, PlaybackChanged
        )
        self._task = asyncio.create_task(self._follow(subscription))

    async def close(self) -> None:
        """Stops following the bus."""
        if self._task is not None:
            task, self._task = self._task, None
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def quiet(self) -> bool:
        """Returns whether nobody speaks."""
        return not self._speaking

    async def _follow(self, subscription: Subscription) -> None:
        try:
            async for event in subscription:
                if isinstance(event, SpeechStarted):
                    self._speaking = True
                elif isinstance(event, SpeechStopped | SpeechAbandoned) or event.playing:
                    self._speaking = False
        finally:
            subscription.close()
