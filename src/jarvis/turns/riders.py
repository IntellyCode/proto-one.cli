from collections.abc import Callable
from dataclasses import dataclass

from jarvis.contracts import Injection


@dataclass(frozen=True)
class Rider:
    """One item that rides with System 1's next query: its `key` and its `injection`."""

    key: str
    injection: Injection


class Riders:
    """The items that ride with System 1's next query.

    `offer` keeps a rider with two callbacks; `withdraw` drops it, waiting or taken. `take`
    removes and returns every waiting rider, oldest first, and keeps its callbacks until the
    query settles it: `absorbed` calls each rider's `absorbed` callback once its lines reached
    System 1's session, and `put_back` offers each again and calls its `returned` callback.
    `waiting(key)` reads whether a rider waits for a query, and `taken(key)` whether a query
    carries it now.
    """

    def __init__(self):
        self._waiting: dict[str, Rider] = {}
        self._calls: dict[str, tuple[Callable[[], None], Callable[[], None]]] = {}

    def offer(self, rider: Rider, absorbed: Callable[[], None], returned: Callable[[], None]):
        """Keeps `rider` for the next query with its `absorbed` and `returned` callbacks."""
        self._waiting[rider.key] = rider
        self._calls[rider.key] = (absorbed, returned)

    def withdraw(self, key: str):
        """Drops the rider `key`, waiting or taken."""
        self._waiting.pop(key, None)
        self._calls.pop(key, None)

    def take(self) -> list[Rider]:
        """Removes and returns every waiting rider, oldest first."""
        riders = list(self._waiting.values())
        self._waiting.clear()
        return riders

    def absorbed(self, riders: list[Rider]):
        """Calls the `absorbed` callback of each of `riders` still kept."""
        for rider in riders:
            calls = self._calls.pop(rider.key, None)
            if calls is not None:
                calls[0]()

    def put_back(self, riders: list[Rider]):
        """Offers each of `riders` still kept again and calls its `returned` callback."""
        for rider in riders:
            calls = self._calls.get(rider.key)
            if calls is not None:
                self._waiting[rider.key] = rider
                calls[1]()

    def waiting(self, key: str) -> bool:
        """Returns whether the rider `key` waits for a query."""
        return key in self._waiting

    def taken(self, key: str) -> bool:
        """Returns whether a query carries the rider `key` now."""
        return key in self._calls and key not in self._waiting
