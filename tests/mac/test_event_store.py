# ruff: noqa: N802

import threading

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.event_store import (
    _READ_ONLY_GRANT,
    EVENT,
    WRITE_ONLY,
    EventStore,
)


class Access:
    """The access status of each entity kind, scripted by the test."""

    def __init__(self, events: int = 3):
        self.states = {EVENT: events}

    def __call__(self, kind: int) -> int:
        """Returns the status of `kind`."""
        return self.states[kind]


class FakeStore:
    """An EventKit store answering access requests."""

    def __init__(self, access: Access):
        self.access = access
        self.requests: list[str] = []
        self.grant = True

    def requestFullAccessToEventsWithCompletion_(self, handler):
        """Records the request and answers it with the scripted grant."""
        self.requests.append("events")
        self.access.states[EVENT] = 3 if self.grant else 2
        handler(self.grant, None)


def add(a: int, b: int) -> int:
    """Returns the sum of `a` and `b`, as the work of a call."""
    return a + b


def build(access: Access, store: FakeStore, timeout_s: float = 1.0) -> EventStore:
    """Returns an EventStore over the fake with the scripted access status."""
    return EventStore(timeout_s, store=store, status=access)


async def test_a_call_returns_its_result():
    access = Access()
    store = build(access, FakeStore(access))
    assert await store.call(EVENT, "events", add, 1, 2) == 3


async def test_a_granted_request_runs_the_work():
    access = Access(events=0)
    fake = FakeStore(access)
    store = build(access, fake)
    await store.call(EVENT, "events", add, 0, 0)
    await store.call(EVENT, "events", add, 0, 0)
    assert fake.requests == ["events"]
    assert access.states[EVENT] == 3


async def test_a_denied_request_names_the_pane():
    access = Access(events=0)
    fake = FakeStore(access)
    fake.grant = False
    store = build(access, fake, 0.5)
    with pytest.raises(AccessError, match="Calendars access for Terminal is off"):
        await store.call(EVENT, "events", add, 0, 0)


async def test_a_write_only_grant_refuses_a_read():
    access = Access(events=WRITE_ONLY)
    store = build(access, FakeStore(access))
    with pytest.raises(AccessError) as raised:
        await store.call(EVENT, "events", add, 0, 0)
    assert str(raised.value) == _READ_ONLY_GRANT


async def test_a_write_past_the_limit_says_it_may_be_saved():
    access = Access()
    door = build(access, FakeStore(access), 0.05)
    release = threading.Event()
    with pytest.raises(TimeoutError, match="may be saved"):
        await door.call(EVENT, "add", release.wait, 5.0, write=True)
    release.set()


async def test_a_read_past_the_limit_raises_a_timeout():
    access = Access()
    door = build(access, FakeStore(access), 0.05)
    release = threading.Event()
    with pytest.raises(TimeoutError):
        await door.call(EVENT, "events", release.wait, 5.0)
    release.set()
