from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import ConversationEnded, OffRecordChanged


class OffRecord:
    """Whether the conversation is off the record.

    `switch(on, now)` sets the state, publishes `OffRecordChanged` and logs it; `follow()`
    switches it off when the conversation ends. The state starts on the record.
    """

    def __init__(self, bus: EventBus):
        self._bus = bus
        self.on = False

    def switch(self, on: bool, now: float) -> bool:
        """Sets the state to `on` and publishes the change; returns whether it changed."""
        if on == self.on:
            return False
        self.on = on
        logger.info("Off the record: {}", on)
        self._bus.publish(OffRecordChanged(ts=now, on=on))
        return True

    async def follow(self) -> None:
        """Switches the state off when the conversation ends; runs until cancelled."""
        subscription = self._bus.subscribe(ConversationEnded)
        try:
            async for event in subscription:
                self.switch(False, event.ts)
        finally:
            subscription.close()
