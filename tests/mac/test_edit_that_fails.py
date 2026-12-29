"""An edit that fails midway leaves the store's event or reminder as it was."""

from datetime import datetime

import pytest

from jarvis.mac.calendar.calendar_book import CalendarBook
from jarvis.mac.calendar.event_args import EditEvent
from jarvis.mac.event_store import EventStore
from jarvis.mac.reminders.reminder_args import EditReminder
from jarvis.mac.reminders.reminder_book import ReminderBook
from tests.mac.eventkit_fake import install


def parse(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


@pytest.fixture
def store(monkeypatch):
    return install(monkeypatch)


def door(store) -> EventStore:
    return EventStore(store=store, status=lambda kind: 3)


def refuse(*args):
    return False, "the account is read-only today"


@pytest.mark.parametrize(
    "change",
    [{"calendar": "Nowhere"}, {"start": "2026-11-16T09:00", "end": "someday"}, {}],
    ids=["unknown calendar", "unreadable date", "refused save"],
)
async def test_an_event_edit_that_fails_midway_leaves_the_event(store, change):
    if not change:
        store.saveEvent_span_error_ = refuse
    with pytest.raises((ValueError, RuntimeError)):
        await CalendarBook(door(store), parse).edit(
            EditEvent(event_id="e1", title="Moved", **change)
        )
    assert store.event.title() == "Dentist"
    assert store.event.startDate().timeIntervalSince1970() == parse("2026-11-15T09:00")


@pytest.mark.parametrize(
    "change",
    [{"list": "Nowhere"}, {"completed_at": "someday"}, {}],
    ids=["unknown list", "unreadable date", "refused save"],
)
async def test_a_reminder_edit_that_fails_midway_leaves_the_reminder(store, change):
    if not change:
        store.saveReminder_commit_error_ = refuse
    with pytest.raises((ValueError, RuntimeError)):
        await ReminderBook(door(store), parse).edit(
            EditReminder(reminder_id="r1", title="Moved", **change)
        )
    assert store.reminder.title() == "Call Kim"
