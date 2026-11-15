# ruff: noqa: N802

from datetime import datetime

import pytest

from jarvis.mac.eventkit_records import (
    due_components,
    due_ts,
    epoch,
    event_record,
    ns_date,
    priority_name,
    reminder_record,
    rule,
)
from jarvis.mac.recurrence import Recurrence

_SELECTOR = (
    "initRecurrenceWithFrequency_interval_daysOfTheWeek_daysOfTheMonth_monthsOfTheYear_"
    "weeksOfTheYear_daysOfTheYear_setPositions_end_"
)


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).timestamp()


class FakeDate:
    """A date whose epoch seconds the test scripts."""

    def __init__(self, ts: float):
        self._ts = ts

    def timeIntervalSince1970(self) -> float:
        """Returns the epoch seconds."""
        return self._ts


class FakeCalendar:
    """A calendar whose title the test scripts."""

    def __init__(self, title: str):
        self._title = title

    def title(self) -> str:
        """Returns the calendar's title."""
        return self._title


class FakeURL:
    """A URL whose absolute string the test scripts."""

    def __init__(self, url: str):
        self._url = url

    def absoluteString(self) -> str:
        """Returns the URL as a string."""
        return self._url


class FakeParticipant:
    """An attendee with a display name and a URL."""

    def __init__(self, name: str, url: str):
        self._name = name
        self._url = FakeURL(url)

    def name(self) -> str:
        """Returns the attendee's display name."""
        return self._name

    def URL(self) -> FakeURL:
        """Returns the attendee's URL."""
        return self._url


class FakeAlarm:
    """An alarm with its offset from the start in seconds, or its absolute time."""

    def __init__(self, relative_offset: float | None, absolute_ts: float | None = None):
        self._relative_offset = relative_offset
        self._absolute_ts = absolute_ts

    def relativeOffset(self) -> float | None:
        """Returns the alarm's offset from the start."""
        return self._relative_offset

    def absoluteDate(self) -> FakeDate | None:
        """Returns the alarm's absolute time, or None when it sits at an offset."""
        return None if self._absolute_ts is None else FakeDate(self._absolute_ts)


class FakeEvent:
    """A calendar event holding the fields `event_record` reads."""

    def __init__(
        self,
        event_id: str = "",
        title: str = "",
        start_ts: float = 0.0,
        end_ts: float = 0.0,
        all_day: bool = False,
        calendar: str = "Home",
        location: str = "",
        notes: str = "",
        recurring: bool = False,
        url: str | None = None,
        availability: int = 0,
        status: int = 0,
        attendees: tuple[FakeParticipant, ...] = (),
        alarms: tuple[FakeAlarm, ...] = (),
    ):
        self._event_id = event_id
        self._title = title
        self._start_ts = start_ts
        self._end_ts = end_ts
        self._all_day = all_day
        self._calendar = FakeCalendar(calendar)
        self._location = location
        self._notes = notes
        self._recurring = recurring
        self._url = None if url is None else FakeURL(url)
        self._availability = availability
        self._status = status
        self._attendees = list(attendees)
        self._alarms = list(alarms)

    def eventIdentifier(self) -> str:
        """Returns the event's identifier."""
        return self._event_id

    def title(self) -> str:
        """Returns the event's title."""
        return self._title

    def startDate(self) -> FakeDate:
        """Returns the start time."""
        return FakeDate(self._start_ts)

    def endDate(self) -> FakeDate:
        """Returns the end time."""
        return FakeDate(self._end_ts)

    def isAllDay(self) -> bool:
        """Returns whether the event lasts the whole day."""
        return self._all_day

    def calendar(self) -> FakeCalendar:
        """Returns the event's calendar."""
        return self._calendar

    def location(self) -> str:
        """Returns the event's location."""
        return self._location

    def notes(self) -> str:
        """Returns the event's notes."""
        return self._notes

    def hasRecurrenceRules(self) -> bool:
        """Returns whether the event repeats."""
        return self._recurring

    def URL(self):
        """Returns the event's URL, or None."""
        return self._url

    def availability(self) -> int:
        """Returns the availability value."""
        return self._availability

    def status(self) -> int:
        """Returns the status value."""
        return self._status

    def attendees(self) -> list[FakeParticipant]:
        """Returns the event's attendees."""
        return list(self._attendees)

    def alarms(self) -> list[FakeAlarm]:
        """Returns the event's alarms."""
        return list(self._alarms)


class FakeReminder:
    """A reminder holding the fields `reminder_record` reads."""

    def __init__(
        self,
        reminder_id: str = "",
        title: str = "",
        components=None,
        list_name: str = "Reminders",
        notes: str = "",
        priority: int = 0,
        completed: bool = False,
        recurring: bool = False,
        url: str | None = None,
        alarms: tuple[FakeAlarm, ...] = (),
    ):
        self._reminder_id = reminder_id
        self._title = title
        self._components = components
        self._calendar = FakeCalendar(list_name)
        self._notes = notes
        self._priority = priority
        self._completed = completed
        self._recurring = recurring
        self._url = None if url is None else FakeURL(url)
        self._alarms = list(alarms)

    def calendarItemIdentifier(self) -> str:
        """Returns the reminder's identifier."""
        return self._reminder_id

    def title(self) -> str:
        """Returns the reminder's title."""
        return self._title

    def dueDateComponents(self):
        """Returns the due date components, or None for an undated reminder."""
        return self._components

    def calendar(self) -> FakeCalendar:
        """Returns the reminder's list."""
        return self._calendar

    def notes(self) -> str:
        """Returns the reminder's notes."""
        return self._notes

    def priority(self) -> int:
        """Returns the priority value."""
        return self._priority

    def isCompleted(self) -> bool:
        """Returns whether the reminder is done."""
        return self._completed

    def hasRecurrenceRules(self) -> bool:
        """Returns whether the reminder repeats."""
        return self._recurring

    def URL(self):
        """Returns the reminder's URL, or None."""
        return self._url

    def alarms(self) -> list[FakeAlarm]:
        """Returns the reminder's alarms."""
        return list(self._alarms)


class FakeRule:
    """A recurrence rule recording the arguments it was built with."""

    def __init__(self):
        self.args = None

    def __getattr__(self, name):
        def build(*args):
            self.args = args
            return self

        return build


class FakeRuleKit:
    """The EventKit recurrence names `rule` builds with."""

    EKRecurrenceFrequencyDaily = 0
    EKRecurrenceFrequencyWeekly = 1
    EKRecurrenceFrequencyMonthly = 2
    EKRecurrenceFrequencyYearly = 3

    class EKRecurrenceDayOfWeek:
        @staticmethod
        def dayOfWeek_(number):
            """Returns the day marker for EventKit's `number`."""
            return ("day", number)

    class EKRecurrenceEnd:
        @staticmethod
        def recurrenceEndWithOccurrenceCount_(count):
            """Returns the count marker."""
            return ("count", count)

        @staticmethod
        def recurrenceEndWithEndDate_(date):
            """Returns the date marker with its epoch seconds."""
            return ("date", date.timeIntervalSince1970())

    class EKRecurrenceRule:
        @staticmethod
        def alloc():
            """Returns a new fake rule."""
            return FakeRule()


def test_ns_date_and_epoch_round_trip():
    assert epoch(ns_date(1_800_000_000.0)) == 1_800_000_000.0


def test_due_ts_reads_the_due_components():
    reminder = FakeReminder(components=due_components("2026-11-15T17:00", None))
    assert due_ts(reminder) == parse("2026-11-15T17:00")


def test_due_components_of_a_date_time_carry_the_hour_and_minute():
    components = due_components("2026-11-15T17:30", None)
    assert (components.year(), components.month(), components.day()) == (2026, 11, 15)
    assert (components.hour(), components.minute()) == (17, 30)


def test_due_components_with_both_raises():
    with pytest.raises(ValueError, match="Give due or due_date"):
        due_components("2026-11-15T17:00", "2026-11-15")


@pytest.mark.parametrize(
    ("value", "name"),
    [(0, "none"), (1, "high"), (4, "high"), (5, "medium"), (6, "low"), (9, "low")],
)
def test_priority_name_maps_the_eventkit_values(value, name):
    assert priority_name(value) == name


def test_event_record_carries_the_event_fields():
    event = FakeEvent(
        event_id="e-1",
        title="Dentist",
        start_ts=parse("2026-11-15T09:00"),
        end_ts=parse("2026-11-15T10:30"),
        calendar="Work",
        location="Main Street",
        notes="Bring the card.",
        recurring=True,
        url="https://example.com/dentist",
        availability=2,
        attendees=(FakeParticipant("Maya", "mailto:maya@example.com"),),
        alarms=(FakeAlarm(-600), FakeAlarm(None)),
    )
    record = event_record(event)
    assert record.event_id == "e-1"
    assert record.title == "Dentist"
    assert record.start_ts == parse("2026-11-15T09:00")
    assert record.end_ts == parse("2026-11-15T10:30")
    assert record.all_day is False
    assert record.calendar == "Work"
    assert record.location == "Main Street"
    assert record.notes == "Bring the card."
    assert record.recurring is True
    assert record.url == "https://example.com/dentist"
    assert record.availability == "tentative"
    assert record.attendees == ["Maya"]
    assert record.alarms_min == [10]


def test_reminder_record_carries_the_reminder_fields():
    reminder = FakeReminder(
        reminder_id="r-1",
        title="Call the garage",
        components=due_components("2026-11-15T17:00", None),
        list_name="Work",
        notes="Before five",
        priority=5,
        completed=True,
        recurring=True,
        url="https://example.com/garage",
    )
    record = reminder_record(reminder)
    assert record.reminder_id == "r-1"
    assert record.title == "Call the garage"
    assert record.due_ts == parse("2026-11-15T17:00")
    assert record.list_name == "Work"
    assert record.notes == "Before five"
    assert record.priority == "medium"
    assert record.all_day is False
    assert record.completed is True
    assert record.recurring is True
    assert record.url == "https://example.com/garage"


def test_rule_builds_a_daily_rule_ending_after_a_count(monkeypatch):
    monkeypatch.setattr("jarvis.mac.eventkit_records.EventKit", FakeRuleKit)
    built = rule(Recurrence(frequency="daily", count=3), parse)
    assert built.args == (0, 1, None, None, None, None, None, None, ("count", 3))
