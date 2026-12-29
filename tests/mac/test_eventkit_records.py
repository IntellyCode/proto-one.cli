"""The records read from EventKit objects, and the values written into them."""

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
from tests.mac.eventkit_fake import (
    Alarm,
    Rule,
    calendar,
    event,
    install,
    participant,
    reminder,
)


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).timestamp()


def _daily() -> Rule:
    return Rule.alloc().initRecurrenceWith(0, 1, None, None, None, None, None, None, None)


def _sounding(offset: float, at: str | None = None) -> Alarm:
    alarm = Alarm(offset, None if at is None else ns_date(parse(at)))
    alarm.setSoundName_("Glass")
    return alarm


def test_ns_date_and_epoch_round_trip():
    assert epoch(ns_date(1_800_000_000.0)) == 1_800_000_000.0


def test_due_ts_reads_the_due_components():
    call = reminder(due="2026-11-15T17:00")
    assert due_ts(call) == parse("2026-11-15T17:00")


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
    dentist = event(
        "e-1",
        "Dentist",
        parse("2026-11-15T09:00"),
        parse("2026-11-15T10:30"),
        Calendar=calendar("Work"),
        Location="Main Street",
        Notes="Bring the card.",
        RecurrenceRules=[_daily()],
        URL=Foundation.NSURL.URLWithString_("https://example.com/dentist"),
        Availability=2,
        Attendees=[participant("Maya", "mailto:maya@example.com")],
        Alarms=[_sounding(-600), _sounding(0.0, "2026-11-15T08:00")],
        LastModifiedDate=ns_date(parse("2026-11-15T10:30")),
        Detached=True,
        BirthdayContactIdentifier="c1",
    )
    record = event_record(dentist)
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
    call = reminder(
        "r-1",
        "Call the garage",
        due="2026-11-15T17:00",
        list_name="Work",
        Notes="Before five",
        Priority=5,
        Completed=True,
        CompletionDate=ns_date(300.0),
        CreationDate=ns_date(100.0),
        RecurrenceRules=[_daily()],
        URL=Foundation.NSURL.URLWithString_("https://example.com/garage"),
        Attendees=[participant("Maya", "mailto:maya@example.com")],
    )
    record = reminder_record(call)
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
    install(monkeypatch)
    built = rule(Recurrence(frequency="daily", count=3), parse)
    assert repr(built) == "rule(0, 1, None, [None, None, None, None, None], end(None, 3))"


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
    held = event(
        StructuredLocation=structured(office),
        TimeZone=Foundation.NSTimeZone.timeZoneWithName_("Europe/Berlin"),
        Alarms=build_alarms([], [], office, "leave"),
        Organizer=participant("Anna", "mailto:anna@example.com"),
    )
    record = event_record(held)
    assert record.place == office
    assert record.time_zone == "Europe/Berlin"
    assert record.alarm_places == ["leave Office"]
    assert record.alarms_min == []
    assert record.organizer == "Anna <anna@example.com>"
    call = reminder(
        Alarms=build_alarms([30], [parse("2026-11-15T08:00")], office, "arrive"),
        StartDateComponents=due_components(None, "2026-11-13"),
        Location="Garage",
    )
    item = reminder_record(call)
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
