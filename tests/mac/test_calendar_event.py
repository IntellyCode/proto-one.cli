from jarvis.mac.calendar.calendar_event import CalendarEvent


def test_a_calendar_event_holds_the_eventkit_fields():
    event = CalendarEvent(
        event_id="evt-1",
        title="Dentist",
        start_ts=1_800_000_000.0,
        end_ts=1_800_003_600.0,
        all_day=False,
        calendar="Home",
        location="High Street 4",
        notes="Bring the form.",
        recurring=True,
        url="https://example.com/visit",
        availability="tentative",
        attendees=["Anna", "ben@example.com"],
        alarms_min=[15, 60],
    )
    assert event.event_id == "evt-1"
    assert event.start_ts == 1_800_000_000.0
    assert event.end_ts == 1_800_003_600.0
    assert event.notes == "Bring the form."
    assert event.recurring is True
    assert event.url == "https://example.com/visit"
    assert event.availability == "tentative"
    assert event.attendees == ["Anna", "ben@example.com"]
    assert event.alarms_min == [15, 60]


def test_the_calendar_fields_default_to_a_plain_single_event():
    event = CalendarEvent(
        event_id="evt-2",
        title="Lunch",
        start_ts=1_800_000_000.0,
        end_ts=1_800_003_600.0,
        all_day=False,
        calendar="Home",
        location="",
        notes="",
    )
    assert event.recurring is False
    assert event.url == ""
    assert event.availability == "busy"
    assert event.attendees == []
    assert event.alarms_min == []
    assert event.status == "none"
