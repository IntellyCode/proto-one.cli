import asyncio
from collections.abc import Callable
from typing import Any

from loguru import logger

from jarvis.bus.subscription import Subscription
from jarvis.contracts.events.event import Event
from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.events.partial_transcript import PartialTranscript
from jarvis.contracts.events.turn_provisional import TurnProvisional
from jarvis.contracts.events.vad_frame import VadFrame

TEXT_EVENTS = (TurnProvisional, PartialTranscript, FinalTranscript)
ID_FIELDS = frozenset(
    {"id", "name", "state", "kind", "mode", "reason", "role", "label", "phase", "outcome"}
)


def describe(event: Event) -> str:
    """Returns the event's class name and its scalar fields as `k=v` words, bodies left out.

    Ints, floats, bools and None are written. A str field is written when its name is `*_id`
    or one of `ID_FIELDS`, and `text` of a `TEXT_EVENTS` event. Every other str field and every
    list or dict field is a body and is left out.
    """
    words = [f"type={type(event).__name__}"]
    for name in type(event).model_fields:
        value = getattr(event, name)
        if value is None or isinstance(value, (bool, int, float)):
            words.append(f"{name}={value}")
        elif isinstance(value, str) and (
            name.endswith("_id")
            or name in ID_FIELDS
            or (name == "text" and isinstance(event, TEXT_EVENTS))
        ):
            words.append(f"{name}={value!r}")
    return " ".join(words)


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
        """Logs `event` at DEBUG, then delivers it to every matching subscription.

        Runs on the loop thread. Every event but `VadFrame` is logged; the line is built only when
        a sink records DEBUG.
        """
        if not isinstance(event, VadFrame):
            logger.opt(lazy=True).debug("Event: {}", lambda: describe(event))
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
