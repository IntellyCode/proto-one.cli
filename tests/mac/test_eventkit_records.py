# ruff: noqa: N802

from datetime import datetime

import Foundation
import pytest

from jarvis.mac.eventkit_records import (
    build_alarms,
    color_hex,
    describe,
    due_components,
    due_ts,
    epoch,
    event_record,
    ns_color,
    ns_date,
    ns_zone,
    priority_name,
    reminder_record,
    rule,
    structured,
)
from jarvis.mac.place import Place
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

    def __init__(self, name: str, url: str, role: int = 1, status: int = 2, me: bool = False):
        self._name = name
        self._url = FakeURL(url)
        self._role = role
        self._status = status
        self._me = me

    def name(self) -> str:
        """Returns the attendee's display name."""
        return self._name

    def participantRole(self) -> int:
        """Returns the attendee's role."""
        return self._role

    def participantStatus(self) -> int:
        """Returns the attendee's reply."""
        return self._status

    def isCurrentUser(self) -> bool:
        """Returns whether the attendee is the owner."""
        return self._me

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

    def structuredLocation(self) -> None:
        """Returns None, the place of a timed alarm."""
        return None

    def type(self) -> int:
        """Returns the sound kind."""
        return 1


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
        alarms: tuple = (),
        rules: tuple = (),
        organizer: FakeParticipant | None = None,
        place=None,
        zone=None,
    ):
        self._rules = list(rules)
        self._organizer = organizer
        self._place = place
        self._zone = zone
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

    def recurrenceRules(self) -> list:
        """Returns the event's repeat rules."""
        return list(self._rules)

    def creationDate(self) -> FakeDate:
        """Returns the creation time, scripted as the start."""
        return FakeDate(self._start_ts)

    def lastModifiedDate(self) -> FakeDate:
        """Returns the change time, scripted as the end."""
        return FakeDate(self._end_ts)

    def calendarItemExternalIdentifier(self) -> str:
        """Returns the external identifier."""
        return f"ext-{self._event_id}"

    def isDetached(self) -> bool:
        """Returns True, the mark of a changed occurrence."""
        return True

    def birthdayContactIdentifier(self) -> str:
        """Returns the birthday contact."""
        return "contact-1"

    def organizer(self) -> FakeParticipant | None:
        """Returns the organizer, or None."""
        return self._organizer

    def structuredLocation(self):
        """Returns the structured location, or None."""
        return self._place

    def timeZone(self):
        """Returns the time zone, or None for a floating event."""
        return self._zone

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
        alarms: tuple = (),
        start=None,
        location: str = "",
    ):
        self._start = start
        self._location = location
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

    def startDateComponents(self):
        """Returns the start date components, or None."""
        return self._start

    def location(self) -> str:
        """Returns the reminder's location text."""
        return self._location

    def timeZone(self) -> None:
        """Returns None, the zone of a floating reminder."""
        return None

    def recurrenceRules(self) -> list:
        """Returns no repeat rules."""
        return []

    def completionDate(self) -> FakeDate:
        """Returns the completion time."""
        return FakeDate(300.0)

    def creationDate(self) -> FakeDate:
        """Returns the creation time."""
        return FakeDate(100.0)

    def lastModifiedDate(self) -> None:
        """Returns None, the change time of a reminder never changed."""
        return None

    def attendees(self) -> list[FakeParticipant]:
        """Returns the people of the shared list."""
        return [FakeParticipant("Maya", "mailto:maya@example.com")]

    def calendarItemExternalIdentifier(self) -> str:
        """Returns the external identifier."""
        return f"ext-{self._reminder_id}"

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
        alarms=(FakeAlarm(-600), FakeAlarm(0.0, parse("2026-11-15T08:00"))),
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
    assert record.alarm_ts == [parse("2026-11-15T08:00")]
    assert record.attendee_details == ["Maya <maya@example.com> required, accepted"]
    assert record.alarm_kinds == ["sound", "sound"]
    assert record.created_ts == parse("2026-11-15T09:00")
    assert record.modified_ts == parse("2026-11-15T10:30")
    assert record.external_id == "ext-e-1"
    assert (record.detached, record.birthday) == (True, True)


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
    assert (record.completed_ts, record.created_ts, record.modified_ts) == (300.0, 100.0, None)
    assert record.attendees == ["Maya <maya@example.com>"]
    assert record.external_id == "ext-r-1"


def test_rule_builds_a_daily_rule_ending_after_a_count(monkeypatch):
    monkeypatch.setattr("jarvis.mac.eventkit_records.EventKit", FakeRuleKit)
    built = rule(Recurrence(frequency="daily", count=3), parse)
    assert built.args == (0, 1, None, None, None, None, None, None, ("count", 3))


def test_rule_passes_positions_days_months_and_set_positions():
    built = rule(
        Recurrence(
            frequency="yearly",
            weekdays=["2tue", "-1fri", "mon"],
            days_of_month=[1, -1],
            months=[3, 9],
            weeks_of_year=[10],
            days_of_year=[100],
            set_positions=[-1],
            until="2027-12-31",
        ),
        parse,
    )
    days = [(day.dayOfTheWeek(), day.weekNumber()) for day in built.daysOfTheWeek()]
    assert days == [(3, 2), (6, -1), (2, 0)]
    assert list(built.daysOfTheMonth()) == [1, -1]
    assert list(built.monthsOfTheYear()) == [3, 9]
    assert list(built.weeksOfTheYear()) == [10]
    assert list(built.daysOfTheYear()) == [100]
    assert list(built.setPositions()) == [-1]


def test_describe_reads_the_rule_back_in_the_schemas_words():
    second_tuesday = rule(Recurrence(frequency="monthly", weekdays=["2tue"], count=6), parse)
    assert describe(second_tuesday) == "monthly, on 2tue, 6 times"
    fortnightly = rule(
        Recurrence(frequency="weekly", interval=2, weekdays=["mon"], until="2027-01-31"), parse
    )
    assert describe(fortnightly) == "every 2 weeks, on mon, until 2027-01-31"


def test_records_read_the_place_and_the_place_alerts():
    office = Place(title="Office", lat=48.1374, lon=11.5755, radius_m=150.0)
    event = FakeEvent(
        place=structured(office),
        zone=Foundation.NSTimeZone.timeZoneWithName_("Europe/Berlin"),
        alarms=tuple(build_alarms([], [], office, "leave")),
        organizer=FakeParticipant("Anna", "mailto:anna@example.com"),
    )
    record = event_record(event)
    assert record.place == office
    assert record.time_zone == "Europe/Berlin"
    assert record.alarm_places == ["leave Office"]
    assert record.alarms_min == []
    assert record.organizer == "Anna <anna@example.com>"
    reminder = FakeReminder(
        alarms=tuple(build_alarms([30], [parse("2026-11-15T08:00")], office, "arrive")),
        start=due_components(None, "2026-11-13"),
        location="Garage",
    )
    item = reminder_record(reminder)
    assert item.alarms_min == [30]
    assert item.alarm_ts == [parse("2026-11-15T08:00")]
    assert item.alarm_places == ["arrive Office"]
    assert item.start_ts == parse("2026-11-13T00:00")
    assert item.location == "Garage"


@pytest.mark.parametrize(
    ("text", "code"), [("orange", "#FF9500"), ("#1badf8", "#1BADF8"), ("63DA38", "#63DA38")]
)
def test_colours_come_from_codes_and_names(text, code):
    assert color_hex(ns_color(text)) == code


def test_an_unknown_colour_names_the_choices():
    with pytest.raises(ValueError, match="one of red, orange"):
        ns_color("teal")


def test_an_unknown_time_zone_raises():
    assert ns_zone("Europe/Berlin").name() == "Europe/Berlin"
    with pytest.raises(ValueError, match="Mars/Olympus is no time zone"):
        ns_zone("Mars/Olympus")
