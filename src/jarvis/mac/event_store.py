import asyncio
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

import EventKit
from loguru import logger

from jarvis.mac.access_error import AccessError

EVENT = EventKit.EKEntityTypeEvent
REMINDER = EventKit.EKEntityTypeReminder
NOT_DETERMINED = 0
FULL_ACCESS = 3
WRITE_ONLY = 4

T = TypeVar("T")

_ACCESS_MESSAGES = {
    EVENT: "Calendars access for Terminal is off; the owner turns it on in System Settings, "
    "Privacy & Security, Calendars.",
    REMINDER: "Reminders access for Terminal is off; the owner turns it on in System Settings, "
    "Privacy & Security, Reminders.",
}
_READ_ONLY_GRANT = (
    "Adding events to the owner's calendar works; reading them needs the owner to grant Full "
    "Access for Terminal in System Settings, Privacy & Security, Calendars."
)
_REQUESTS = {
    EVENT: "requestFullAccessToEventsWithCompletion_",
    REMINDER: "requestFullAccessToRemindersWithCompletion_",
}

TIMEOUT_S = 10.0
"""The longest one Calendar or Reminders call takes, in seconds."""


class EventStore:
    """The door to EventKit: one EKEventStore, access per kind, calls on a thread with a deadline.

    `call(kind, name, work, *args, write=False)` asks for access to `kind`, runs `work` with
    `args` on a worker thread, and returns its result within `timeout_s` seconds, logging the
    call under `name`. `fetch_reminders(predicate)` blocks until EventKit returns the reminders
    matching `predicate`. The first call of each kind asks macOS for full access while the
    status is undetermined; a denied or unanswered request raises `AccessError` naming Calendars
    or Reminders for the terminal app. Event writes run with full or write-only access; event
    reads need full access, and a write-only grant answers a read with the line naming the grant
    to give.
    """

    def __init__(
        self,
        timeout_s: float = TIMEOUT_S,
        store: Any = None,
        status: Callable[[int], int] | None = None,
    ):
        self._timeout_s = timeout_s
        self._store = EventKit.EKEventStore.alloc().init() if store is None else store
        self.store = self._store
        self._status = (
            EventKit.EKEventStore.authorizationStatusForEntityType_ if status is None else status
        )

    @contextmanager
    def editing(self, item: Any) -> Iterator[None]:
        """Returns `item` to what the store holds when the block that edits it raises."""
        try:
            yield
        except Exception:
            item.rollback()
            raise

    async def call(
        self, kind: int, name: str, work: Callable[..., T], *args: Any, write: bool = False
    ) -> T:
        """Runs `work` with `args` against EventKit within `timeout_s` seconds."""
        started = time.monotonic()
        await self._ensure_access(kind, write)
        try:
            result = await asyncio.wait_for(asyncio.to_thread(work, *args), self._timeout_s)
        except TimeoutError as error:
            if write:
                raise TimeoutError(
                    f"EventKit {name} ran past {self._timeout_s:g} s and may be saved; read the "
                    "list once before adding it again."
                ) from error
            raise TimeoutError(f"EventKit {name} ran past {self._timeout_s:g} s") from error
        logger.debug("EventKit call: name={} took_s={:.2f}", name, time.monotonic() - started)
        return result

    def fetch_reminders(self, predicate: Any) -> list[Any]:
        """Returns the reminders matching `predicate`, waiting for EventKit's reply."""
        done = threading.Event()
        found: list[list[Any]] = []

        def handler(reminders: Any):
            found.append(list(reminders or []))
            done.set()

        self._store.fetchRemindersMatchingPredicate_completion_(predicate, handler)
        if not done.wait(self._timeout_s):
            raise TimeoutError(f"EventKit returned no reminders within {self._timeout_s} seconds.")
        return found[0]

    async def _ensure_access(self, kind: int, write: bool = False):
        try:
            await asyncio.wait_for(asyncio.to_thread(self._access, kind, write), self._timeout_s)
        except TimeoutError as error:
            raise AccessError(_ACCESS_MESSAGES[kind]) from error

    def _access(self, kind: int, write: bool):
        state = self._status(kind)
        if state == FULL_ACCESS or (write and kind == EVENT and state == WRITE_ONLY):
            return
        if state == WRITE_ONLY and kind == EVENT:
            raise AccessError(_READ_ONLY_GRANT)
        if state == NOT_DETERMINED and self._request(kind):
            return
        raise AccessError(_ACCESS_MESSAGES[kind])

    def _request(self, kind: int) -> bool:
        done = threading.Event()
        granted: list[bool] = []

        def handler(ok: bool, error: Any):
            granted.append(bool(ok))
            done.set()

        getattr(self._store, _REQUESTS[kind])(handler)
        return done.wait(self._timeout_s) and granted[0]
