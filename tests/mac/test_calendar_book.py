from datetime import datetime

import pytest

from jarvis.mac.calendar.calendar_book import CalendarBook
from jarvis.mac.calendar.event_args import AddEvent, EditEvent
from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.eventkit_records import color_hex, describe, rule
from jarvis.mac.place import Place
from jarvis.mac.recurrence import Recurrence
from tests.mac.eventkit_fake import Alarm, FakeStore, Source, calendar, event, install
from tests.mac.recording_door import RecordingDoor


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).timestamp()


@pytest.fixture(autouse=True)
def fake_eventkit(monkeypatch):
    """Routes EventKit's factories through the fakes."""
    install(monkeypatch)


def make_book(store: FakeStore) -> tuple[CalendarBook, RecordingDoor]:
    """Returns a book over `store` and the door that records its calls."""
    door = RecordingDoor(store)
    return CalendarBook(door, parse), door


async def test_calendars_come_by_account_with_writability_and_the_default():
    home = calendar("Home", "iCloud")
    work = calendar("Work", "Google", AllowsContentModifications=False)
    book, door = make_book(FakeStore(calendars=(home, work), default=home))
    rows = await book.calendars()
    shared = {
        "color": "#1BADF8",
        "kind": "caldav",
        "entities": ["events"],
        "availabilities": ["busy", "free"],
    }
    assert rows == [
        CalendarInfo(
            title="Work",
            account="Google",
            writable=False,
            default=False,
            **shared,
        ),
        CalendarInfo(title="Home", account="iCloud", writable=True, default=True, **shared),
    ]
    assert door.calls == [("calendars", False)]


async def test_sources_refresh_and_name_each_account_with_its_type():
    store = FakeStore(sources=(Source("iCloud", 2), Source("Birthdays", 5)))
    book, _ = make_book(store)
    assert await book.sources(refresh=True) == [("Birthdays", "birthdays"), ("iCloud", "caldav")]
    assert store.refreshed == 1


async def test_external_finds_the_event_and_reads_its_dates_and_marks():
    standup = event("evt-1", "Dentist", 100.0, 200.0, Alarms=[Alarm(-300.0)])
    book, _ = make_book(FakeStore(events=(standup, event("evt-2", "Other", 50.0, 60.0))))
    records = await book.external("ext-evt-1")
    assert [record.event_id for record in records] == ["evt-1"]
    assert records[0].created_ts == 100.0
    assert records[0].modified_ts is None
    assert records[0].external_id == "ext-evt-1"
    assert records[0].alarm_kinds == ["display"]
    assert (records[0].detached, records[0].birthday) == (False, False)


async def test_a_new_repeat_replaces_the_rule():
    standup = event("evt-1", "Standup", 100.0, 200.0)
    standup.addRecurrenceRule_(rule(Recurrence(frequency="weekly"), parse))
    book, _ = make_book(FakeStore(events=(standup,)))
    await book.edit(EditEvent(event_id="evt-1", recurrence=Recurrence(frequency="monthly")))
    assert [describe(item) for item in standup.recurrenceRules()] == ["monthly"]


async def test_a_new_place_replaces_the_place():
    standup = event("evt-1", "Standup", 100.0, 200.0)
    book, _ = make_book(FakeStore(events=(standup,)))
    await book.edit(EditEvent(event_id="evt-1", place=Place(title="Office", lat=1.0, lon=2.0)))
    record = await book.edit(
        EditEvent(event_id="evt-1", place=Place(title="Lab", lat=3.0, lon=4.0))
    )
    assert record.place == Place(title="Lab", lat=3.0, lon=4.0)


async def test_events_come_by_start_from_the_calendar_named():
    home = calendar("Home")
    later = event("b", "Standup", 200.0, 300.0)
    earlier = event("a", "Dentist", 100.0, 150.0)
    store = FakeStore(calendars=(home,), default=home, events=(later, earlier))
    book, door = make_book(store)
    records = await book.events(0.0, 1000.0, calendar="Home")
    assert [record.event_id for record in records] == ["a", "b"]
    assert store.predicates[-1] == ("events", [home])
    assert door.calls == [("events", False)]


async def test_add_without_end_is_one_hour():
    home = calendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, door = make_book(store)
    record = await book.add(AddEvent(title="Dentist", start="2026-11-15T09:00", calendar="Home"))
    saved, span = store.saved[0]
    assert span == 0
    elapsed = saved.endDate().timeIntervalSince1970() - saved.startDate().timeIntervalSince1970()
    assert elapsed == 3600
    assert record.title == "Dentist"
    assert record.end_ts - record.start_ts == 3600
    assert door.calls == [("add", True)]


async def test_add_sets_the_url_availability_alarm_and_repeat():
    home = calendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    recurrence = Recurrence(frequency="weekly", weekdays=["mon"])
    record = await book.add(
        AddEvent(
            title="Standup",
            start="2026-11-16T09:00",
            calendar="Home",
            url="https://example.com/standup",
            availability="free",
            alarms_min=[10],
            recurrence=recurrence,
        )
    )
    saved, _ = store.saved[0]
    assert saved.availability() == 1
    assert saved.URL().absoluteString() == "https://example.com/standup"
    assert [alarm.relativeOffset() for alarm in saved.alarms()] == [-600.0]
    assert describe(saved.recurrenceRules()[0]) == "weekly, on mon"
    assert record.availability == "free"
    assert record.url == "https://example.com/standup"
    assert record.alarms_min == [10]
    assert record.recurring is True


async def test_an_add_to_an_unknown_account_names_every_calendar():
    home = calendar("Home")
    work = calendar("Work", account="Work")
    store = FakeStore(calendars=(home, work), default=work)
    book, _ = make_book(store)
    with pytest.raises(
        ValueError,
        match=r"No calendar is Home in Gmail; the calendars are Home \(iCloud\), Work \(Work\).",
    ):
        await book.add(
            AddEvent(title="Lunch", start="2026-11-20T12:00", calendar="Home", account="Gmail")
        )
    assert store.saved == []


async def test_a_read_only_calendar_refuses_the_add():
    home = calendar("Home")
    work = calendar("Work", AllowsContentModifications=False)
    store = FakeStore(calendars=(home, work), default=home)
    book, _ = make_book(store)
    with pytest.raises(
        ValueError, match="The calendar Work is read-only; the writable calendars are Home."
    ):
        await book.add(AddEvent(title="Standup", start="2026-11-16T09:00", calendar="Work"))


async def test_edit_changes_the_fields_named():
    standup = event("evt-1", "Dentist", 100.0, 200.0, Alarms=[Alarm(-900.0)])
    store = FakeStore(events=(standup,))
    book, door = make_book(store)
    record = await book.edit(
        EditEvent(event_id="evt-1", title="Dentist visit", notes="Form", alarms_min=[5])
    )
    saved, span = store.saved[0]
    assert saved.title() == "Dentist visit"
    assert saved.notes() == "Form"
    assert [alarm.relativeOffset() for alarm in saved.alarms()] == [-300.0]
    assert span == 0
    assert record.title == "Dentist visit"
    assert door.calls == [("edit", True)]


async def test_edit_moves_the_event_to_the_calendar_named():
    standup = event("evt-1", "Dentist", 100.0, 200.0)
    home = calendar("Home")
    work = calendar("Work", "Google")
    store = FakeStore(calendars=(home, work), default=home, events=(standup,))
    book, _ = make_book(store)
    await book.edit(EditEvent(event_id="evt-1", calendar="Work", account="Google"))
    assert standup.calendar() is work


async def test_clear_recurrence_removes_the_rules():
    standup = event("evt-1", "Standup", 100.0, 200.0)
    standup.addRecurrenceRule_(rule(Recurrence(frequency="daily"), parse))
    store = FakeStore(events=(standup,))
    book, _ = make_book(store)
    await book.edit(EditEvent(event_id="evt-1", clear_recurrence=True))
    assert standup.recurrenceRules() == []
    assert standup.hasRecurrenceRules() is False


async def test_an_unknown_event_identifier_raises():
    book, _ = make_book(FakeStore(events=()))
    with pytest.raises(ValueError, match="No event has the identifier evt-9"):
        await book.item("evt-9")


async def test_item_returns_the_event():
    standup = event("evt-1", "Dentist", 100.0, 200.0)
    book, _ = make_book(FakeStore(events=(standup,)))
    record = await book.item("evt-1")
    assert record.event_id == "evt-1"
    assert record.title == "Dentist"


async def test_delete_removes_the_occurrence_and_names_it():
    standup = event("evt-1", "Dentist", 100.0, 200.0, Calendar=calendar("Home"))
    store = FakeStore(events=(standup,))
    book, door = make_book(store)
    line = await book.delete("evt-1", None, "this")
    assert line == "Dentist, Home"
    assert store.removed == [(standup, 0)]
    assert door.calls == [("delete", True)]


async def test_create_uses_the_account_named():
    store = FakeStore(sources=(Source("iCloud"), Source("Google")))
    book, _ = make_book(store)
    line = await book.create("Trips", "Google")
    saved = store.saved_calendars[0]
    assert saved.title() == "Trips"
    assert saved.source().title() == "Google"
    assert line == "Added the calendar Trips in Google."


async def test_create_falls_through_to_the_first_account_that_takes_calendars():
    home = calendar("Home", "Local")
    store = FakeStore(
        calendars=(home,),
        default=home,
        sources=(Source("Local"), Source("iCloud")),
    )
    store.refusing = {"Local"}
    book, _ = make_book(store)
    line = await book.create("Trips")
    assert line == "Added the calendar Trips in iCloud."
    assert store.saved_calendars[0].source().title() == "iCloud"


async def test_create_in_a_refusing_account_names_the_open_accounts():
    home = calendar("Home", "Local")
    store = FakeStore(
        calendars=(home,),
        default=home,
        sources=(Source("Local"), Source("iCloud")),
    )
    store.refusing = {"Local"}
    book, _ = make_book(store)
    match = (
        "The account Local refuses new calendars; the accounts that take them or are yet "
        "untried are iCloud."
    )
    with pytest.raises(ValueError, match=match):
        await book.create("Trips", "Local")


async def test_a_sound_alarm_carries_its_sound():
    home = calendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    await book.add(
        AddEvent(
            title="Standup",
            start="2026-11-16T09:00",
            calendar="Home",
            alarms_min=[10],
            alarm_kind="sound",
            alarm_sound="Glass",
        )
    )
    saved, _ = store.saved[0]
    assert saved.alarms()[0].relativeOffset() == -600.0
    assert saved.alarms()[0].soundName() == "Glass"


async def test_a_mail_alarm_carries_the_address():
    home = calendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    await book.add(
        AddEvent(
            title="Standup",
            start="2026-11-16T09:00",
            calendar="Home",
            alarms_min=[10],
            alarm_kind="mail",
            alarm_email="alex@example.com",
        )
    )
    saved, _ = store.saved[0]
    assert saved.alarms()[0].relativeOffset() == -600.0
    assert saved.alarms()[0].emailAddress() == "alex@example.com"


async def test_rename_and_remove_the_calendar_named():
    home = calendar("Home", "iCloud")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    assert await book.rename("Home", "House") == "Renamed the calendar Home to House."
    assert home.title() == "House"
    assert await book.remove("House") == "Removed the calendar House."
    assert store.removed_calendars == [home]


async def test_a_failed_save_raises_the_stores_error():
    home = calendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    store.save_ok = False
    book, _ = make_book(store)
    with pytest.raises(RuntimeError, match="the calendar refused the write"):
        await book.add(AddEvent(title="Dentist", start="2026-11-15T09:00", calendar="Home"))


async def test_add_pins_the_place_zone_and_every_kind_of_alert():
    home = calendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    office = Place(title="Office", lat=48.1374, lon=11.5755, radius_m=150.0)
    record = await book.add(
        AddEvent(
            title="Review",
            start="2026-11-16T09:00",
            calendar="Home",
            place=office,
            time_zone="America/New_York",
            alarms_min=[10],
            alarm_at=["2026-11-15T18:00"],
            alarm_place=office,
            alarm_on="leave",
        )
    )
    saved, _ = store.saved[0]
    assert saved.timeZone().name() == "America/New_York"
    assert saved.structuredLocation().geoLocation().coordinate() == (48.1374, 11.5755)
    assert record.place == office
    assert record.time_zone == "America/New_York"
    assert record.alarms_min == [10]
    assert record.alarm_ts == [parse("2026-11-15T18:00")]
    assert record.alarm_places == ["leave Office"]


async def test_an_unknown_time_zone_refuses_the_add():
    home = calendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    with pytest.raises(ValueError, match="Mars/Olympus is no time zone"):
        await book.add(
            AddEvent(
                title="Review", start="2026-11-16T09:00", calendar="Home", time_zone="Mars/Olympus"
            )
        )
    assert store.saved == []


async def test_an_alert_in_an_edit_replaces_the_whole_set():
    standup = event("evt-1", "Dentist", 100.0, 200.0, Alarms=[Alarm(-900.0)])
    store = FakeStore(events=(standup,))
    book, _ = make_book(store)
    record = await book.edit(EditEvent(event_id="evt-1", alarm_at=["2026-11-15T08:00"]))
    assert record.alarms_min == []
    assert record.alarm_ts == [parse("2026-11-15T08:00")]


async def test_an_edit_naming_only_the_proximity_keeps_the_alerts():
    standup = event("evt-1", "Dentist", 100.0, 200.0, Alarms=[Alarm(-900.0)])
    store = FakeStore(events=(standup,))
    book, _ = make_book(store)
    record = await book.edit(EditEvent(event_id="evt-1", alarm_on="leave"))
    assert record.alarms_min == [15]


async def test_an_edit_takes_the_place_and_the_zone_away():
    standup = event("evt-1", "Dentist", 100.0, 200.0)
    store = FakeStore(events=(standup,))
    book, _ = make_book(store)
    await book.edit(
        EditEvent(event_id="evt-1", place=Place(title="Office", lat=1.0, lon=2.0), time_zone="UTC")
    )
    record = await book.edit(EditEvent(event_id="evt-1", place=None, time_zone=None))
    assert record.place is None
    assert record.time_zone == ""


async def test_create_and_rename_set_the_colour():
    home = calendar("Home", "iCloud")
    store = FakeStore(calendars=(home,), default=home, sources=(Source("iCloud"),))
    book, _ = make_book(store)
    await book.create("Trips", "iCloud", color="orange")
    assert color_hex(store.saved_calendars[0].color()) == "#FF9500"
    assert await book.rename("Home", color="#63DA38") == "The calendar Home is now #63DA38."
    assert home.title() == "Home"


async def test_a_rename_with_neither_name_nor_colour_raises():
    home = calendar("Home")
    book, _ = make_book(FakeStore(calendars=(home,), default=home))
    with pytest.raises(ValueError, match="Give new_name, color or both."):
        await book.rename("Home")
