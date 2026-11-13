from jarvis.bus.subscription import Subscription
from jarvis.contracts.events.event import Event


def take_held(subscription: Subscription) -> list[Event]:
    """Returns the held events in arrival order and empties the store."""
    events = list(subscription._events)
    subscription._events.clear()
    subscription._lossy_held = 0
    return events
