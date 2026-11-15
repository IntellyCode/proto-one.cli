# ruff: noqa: N802

from datetime import datetime

import Foundation
import pytest

from jarvis.mac.calendar_book import CalendarBook
from jarvis.mac.recurrence import Recurrence


def parse(text: str) -> float:
    """Returns the epoch seconds of the ISO date or date-time `text`, in the local zone."""
    return datetime.fromisoformat(text).timestamp()


class FakeSource:
    """An account holding calendars."""

    def __init__(self, title: str, source_type: int = 2):
        self._title = title
        self._source_type = source_type

    def title(self) -> str:
        """Returns the account's title."""
        return self._title

    def sourceType(self) -> int:
        """Returns the account's type."""
        return self._source_type


class FakeError:
    """An EventKit error carrying its code."""

    def __init__(self, code: int):
        self._code = code

    def code(self) -> int:
        """Returns the error's code."""
        return self._code


class FakeCalendar:
    """A calendar whose title, account and writability the test scripts."""

    def __init__(
        self,
        title: str,
        account: str = "iCloud",
        writable: bool = True,
        identifier: str | None = None,
    ):
        self._title = title
        self._source = FakeSource(account)
        self._writable = writable
        self._identifier = identifier or f"cal-{title}-{account}"

    def title(self) -> str:
        """Returns the calendar's title."""
        return self._title

    def setTitle_(self, title: str):
        """Sets the title."""
        self._title = title

    def source(self) -> FakeSource:
        """Returns the calendar's account."""
        return self._source

    def setSource_(self, source: FakeSource):
        """Sets the account."""
        self._source = source

    def allowsContentModifications(self) -> bool:
        """Returns whether the calendar takes new events."""
        return self._writable

    def calendarIdentifier(self) -> str:
        """Returns the calendar's identifier."""
        return self._identifier


class FakeParticipant:
    """An event attendee with a display name and an email address."""

    def __init__(self, name: str | None, email: str):
        self._name = name
        self._url = Foundation.NSURL.URLWithString_(f"mailto:{email}")

    def name(self) -> str | None:
        """Returns the display name, or None when EventKit holds none."""
        return self._name

    def URL(self) -> Foundation.NSURL:
        """Returns the attendee's address as a mailto URL."""
        return self._url


class FakeAlarm:
    """An event alarm with its offset from the start."""

    def __init__(
        self,
        minutes: int | None = None,
        offset: float | None = None,
        sound: str | None = None,
        email: str | None = None,
    ):
        if offset is not None:
            self._offset = offset
        else:
            self._offset = None if minutes is None else -60.0 * minutes
        self._sound = sound
        self._email = email

    def relativeOffset(self) -> float | None:
        """Returns the seconds before the start, or None for an absolute alarm."""
        return self._offset

    def setSoundName_(self, sound: str):
        """Sets the sound the alarm plays."""
        self._sound = sound

    def soundName(self) -> str | None:
        """Returns the sound the alarm plays, or None for a silent alarm."""
        return self._sound

    def setEmailAddress_(self, email: str):
        """Sets the address that receives the mail alert."""
        self._email = email

    def emailAddress(self) -> str | None:
        """Returns the address that receives the mail alert, or None for another alert."""
        return self._email


class FakeRule:
    """A recurrence rule as the fake EventKit builds it."""

    def __init__(self, recurrence: Recurrence):
        self.recurrence = recurrence


class FakeEvent:
    """A calendar event holding the fields EventKit exposes and the setters the book calls."""

    def __init__(
        self,
        event_id: str = "",
        title: str = "",
        start_ts: float = 0.0,
        end_ts: float = 0.0,
        all_day: bool = False,
        calendar: FakeCalendar | None = None,
        location: str = "",
        notes: str = "",
        url: str = "",
        availability: int = 0,
        attendees: tuple[FakeParticipant, ...] = (),
        alarms: tuple[FakeAlarm, ...] = (),
    ):
        self._event_id = event_id
        self._title = title
        self._start_ts = start_ts
        self._end_ts = end_ts
        self._all_day = all_day
        self._calendar = calendar or FakeCalendar("Home")
        self._location = location
        self._notes = notes
        self._url = Foundation.NSURL.URLWithString_(url) if url else None
        self._availability = availability
        self._attendees = list(attendees)
        self._alarms = list(alarms)
        self._rules: list[FakeRule] = []

    def eventIdentifier(self) -> str:
        """Returns the event's identifier."""
        return self._event_id

    def title(self) -> str:
        """Returns the event's title."""
        return self._title

    def setTitle_(self, title: str):
        """Sets the title."""
        self._title = title

    def startDate(self) -> Foundation.NSDate:
        """Returns the start time."""
        return Foundation.NSDate.dateWithTimeIntervalSince1970_(self._start_ts)

    def setStartDate_(self, date: Foundation.NSDate):
        """Sets the start time."""
        self._start_ts = date.timeIntervalSince1970()

    def endDate(self) -> Foundation.NSDate:
        """Returns the end time."""
        return Foundation.NSDate.dateWithTimeIntervalSince1970_(self._end_ts)

    def setEndDate_(self, date: Foundation.NSDate):
        """Sets the end time."""
        self._end_ts = date.timeIntervalSince1970()

    def isAllDay(self) -> bool:
        """Returns whether the event lasts whole days."""
        return self._all_day

    def setAllDay_(self, all_day: bool):
        """Sets whether the event lasts whole days."""
        self._all_day = bool(all_day)

    def calendar(self) -> FakeCalendar:
        """Returns the event's calendar."""
        return self._calendar

    def setCalendar_(self, calendar: FakeCalendar):
        """Sets the calendar."""
        self._calendar = calendar

    def location(self) -> str:
        """Returns the place."""
        return self._location

    def setLocation_(self, location: str):
        """Sets the place."""
        self._location = location

    def notes(self) -> str:
        """Returns the notes."""
        return self._notes

    def setNotes_(self, notes: str):
        """Sets the notes."""
        self._notes = notes

    def URL(self) -> Foundation.NSURL | None:
        """Returns the event's URL, or None when it holds none."""
        return self._url

    def setURL_(self, url: Foundation.NSURL | None):
        """Sets the URL."""
        self._url = url

    def availability(self) -> int:
        """Returns the availability the event shows in its calendar."""
        return self._availability

    def status(self) -> int:
        """Returns the event's status."""
        return 0

    def setAvailability_(self, availability: int):
        """Sets the availability."""
        self._availability = availability

    def attendees(self) -> list[FakeParticipant]:
        """Returns the attendees."""
        return list(self._attendees)

    def alarms(self) -> list[FakeAlarm]:
        """Returns the alarms."""
        return list(self._alarms)

    def addAlarm_(self, alarm: FakeAlarm):
        """Adds an alarm."""
        self._alarms.append(alarm)

    def removeAlarm_(self, alarm: FakeAlarm):
        """Removes an alarm."""
        self._alarms.remove(alarm)

    def hasRecurrenceRules(self) -> bool:
        """Returns whether the event repeats."""
        return bool(self._rules)

    def recurrenceRules(self) -> list[FakeRule]:
        """Returns the repeat rules."""
        return list(self._rules)

    def addRecurrenceRule_(self, rule: FakeRule):
        """Adds a repeat rule."""
        self._rules.append(rule)

    def removeRecurrenceRule_(self, rule: FakeRule):
        """Removes a repeat rule."""
        self._rules.remove(rule)


class FakeEventKit:
    """The EventKit names the book uses to build events, alarms and calendars."""

    EKSpanThisEvent = 0
    EKSpanFutureEvents = 1
    EKSourceTypeLocal = 0

    class EKEvent:
        @staticmethod
        def eventWithEventStore_(store) -> FakeEvent:
            """Returns a new fake event."""
            return FakeEvent()

    class EKAlarm:
        @staticmethod
        def alarmWithRelativeOffset_(offset: float) -> FakeAlarm:
            """Returns an alarm `offset` seconds from the start."""
            return FakeAlarm(offset=offset)

    class EKCalendar:
        @staticmethod
        def calendarForEntityType_eventStore_(kind: int, store) -> FakeCalendar:
            """Returns a new fake calendar."""
            return FakeCalendar("new")


class FakeStore:
    """An EventKit store held in Python lists, with each selector the book calls."""

    def __init__(
        self,
        calendars: tuple[FakeCalendar, ...] = (),
        default: FakeCalendar | None = None,
        sources: tuple[FakeSource, ...] = (),
        events: tuple[FakeEvent, ...] = (),
        no_default: bool = False,
    ):
        self.calendars = list(calendars)
        self.default = None if no_default else default or FakeCalendar("Home")
        self.source_list = list(sources) or [FakeSource("iCloud")]
        self.events = list(events)
        self.saved: list[tuple[FakeEvent, int]] = []
        self.removed: list[tuple[FakeEvent, int]] = []
        self.saved_calendars: list[FakeCalendar] = []
        self.removed_calendars: list[FakeCalendar] = []
        self.predicates: list[tuple] = []
        self.save_ok = True
        self.refusing: set[str] = set()

    def calendarsForEntityType_(self, kind: int) -> list[FakeCalendar]:
        """Returns the store's calendars."""
        return list(self.calendars)

    def defaultCalendarForNewEvents(self) -> FakeCalendar | None:
        """Returns the default calendar, or None in the no-default mode."""
        return self.default

    def sources(self) -> list[FakeSource]:
        """Returns the store's accounts."""
        return list(self.source_list)

    def predicateForEventsWithStartDate_endDate_calendars_(self, start, end, calendars):
        """Returns the range and its calendars."""
        predicate = (start.timeIntervalSince1970(), end.timeIntervalSince1970(), calendars)
        self.predicates.append(predicate)
        return predicate

    def eventsMatchingPredicate_(self, predicate) -> list[FakeEvent]:
        """Returns the store's events."""
        return list(self.events)

    def eventWithIdentifier_(self, identifier: str) -> FakeEvent | None:
        """Returns the event with `identifier`, or None."""
        for event in self.events:
            if event.eventIdentifier() == identifier:
                return event
        return None

    def saveEvent_span_error_(self, event, span, error):
        """Records the saved event and reports the scripted outcome."""
        if not self.save_ok:
            return (False, "the calendar refused the write")
        self.saved.append((event, span))
        return (True, None)

    def removeEvent_span_error_(self, event, span, error):
        """Removes the event and reports the scripted outcome."""
        if not self.save_ok:
            return (False, "the calendar refused the write")
        self.events.remove(event)
        self.removed.append((event, span))
        return (True, None)

    def saveCalendar_commit_error_(self, calendar, commit, error):
        """Records the saved calendar and reports the scripted outcome."""
        if not self.save_ok:
            return (False, "the account refused the calendar")
        if calendar.source().title() in self.refusing:
            return (False, FakeError(17))
        self.saved_calendars.append(calendar)
        if calendar not in self.calendars:
            self.calendars.append(calendar)
        return (True, None)

    def removeCalendar_commit_error_(self, calendar, commit, error):
        """Removes the calendar and reports the scripted outcome."""
        if not self.save_ok:
            return (False, "the account refused the removal")
        self.calendars.remove(calendar)
        self.removed_calendars.append(calendar)
        return (True, None)


class FakeDoor:
    """The EventKit door, running each work function in the calling thread."""

    def __init__(self, store: FakeStore):
        self.store = store
        self.calls: list[tuple[str, bool]] = []

    async def call(self, kind: int, name: str, work, *args, write: bool = False):
        """Runs `work` on `args` and records the call."""
        self.calls.append((name, write))
        return work(*args)


@pytest.fixture(autouse=True)
def fake_eventkit(monkeypatch):
    """Routes the book's EventKit names and repeat rules through the fakes."""

    def fake_rule(recurrence, parser):
        if recurrence.count is not None and recurrence.until is not None:
            raise ValueError("Give count or until, one of them.")
        return FakeRule(recurrence)

    monkeypatch.setattr("jarvis.mac.calendar_book.EventKit", FakeEventKit)
    monkeypatch.setattr("jarvis.mac.calendar_book.rule", fake_rule)


def make_book(store: FakeStore) -> tuple[CalendarBook, FakeDoor]:
    """Returns a book over `store` and the door that records its calls."""
    door = FakeDoor(store)
    return CalendarBook(door, parse), door


async def test_calendars_come_by_account_with_writability_and_the_default():
    home = FakeCalendar("Home", "iCloud")
    work = FakeCalendar("Work", "Google", writable=False)
    book, door = make_book(FakeStore(calendars=(home, work), default=home))
    rows = await book.calendars()
    assert rows == [("Work", "Google", False, False), ("Home", "iCloud", True, True)]
    assert door.calls == [("calendars", False)]


async def test_events_come_by_start_from_the_calendar_named():
    home = FakeCalendar("Home")
    later = FakeEvent("b", "Standup", 200.0, 300.0)
    earlier = FakeEvent("a", "Dentist", 100.0, 150.0)
    store = FakeStore(calendars=(home,), default=home, events=(later, earlier))
    book, door = make_book(store)
    records = await book.events(0.0, 1000.0, calendar="Home")
    assert [record.event_id for record in records] == ["a", "b"]
    assert store.predicates[-1][2] == [home]
    assert door.calls == [("events", False)]


async def test_add_without_end_is_one_hour():
    home = FakeCalendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, door = make_book(store)
    record = await book.add("Dentist", "2026-11-15T09:00")
    saved, span = store.saved[0]
    assert span == 0
    elapsed = saved.endDate().timeIntervalSince1970() - saved.startDate().timeIntervalSince1970()
    assert elapsed == 3600
    assert record.title == "Dentist"
    assert record.end_ts - record.start_ts == 3600
    assert door.calls == [("add", True)]


async def test_add_sets_the_url_availability_alarm_and_repeat():
    home = FakeCalendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    recurrence = Recurrence(frequency="weekly", weekdays=["mon"])
    record = await book.add(
        "Standup",
        "2026-11-16T09:00",
        url="https://example.com/standup",
        availability="free",
        alarms_min=[10],
        recurrence=recurrence,
    )
    saved, _ = store.saved[0]
    assert saved.availability() == 1
    assert saved.URL().absoluteString() == "https://example.com/standup"
    assert [alarm.relativeOffset() for alarm in saved.alarms()] == [-600.0]
    assert saved.recurrenceRules()[0].recurrence == recurrence
    assert record.availability == "free"
    assert record.url == "https://example.com/standup"
    assert record.alarms_min == [10]
    assert record.recurring is True


async def test_add_with_an_account_goes_to_that_accounts_calendar():
    work = FakeCalendar("IntellyCode", account="IntellyCode")
    home = FakeCalendar("Home")
    store = FakeStore(calendars=(work, home), default=work)
    book, _ = make_book(store)
    record = await book.add("Coffee with Anna", "2026-11-20T15:00", account="iCloud")
    assert record.calendar == "Home"


async def test_an_account_add_finds_its_main_calendar():
    family = FakeCalendar("Family events", account="iCloud")
    personal = FakeCalendar("Personal", account="iCloud")
    work = FakeCalendar("Work", account="Work")
    store = FakeStore(calendars=(family, personal, work), default=work)
    book, _ = make_book(store)
    record = await book.add("Lunch", "2026-11-20T12:00", account="iCloud")
    assert record.calendar == "Personal"


async def test_a_read_only_calendar_refuses_the_add():
    home = FakeCalendar("Home")
    work = FakeCalendar("Work", writable=False)
    store = FakeStore(calendars=(home, work), default=home)
    book, _ = make_book(store)
    with pytest.raises(
        ValueError, match="The calendar Work is read-only; the writable calendars are Home."
    ):
        await book.add("Standup", "2026-11-16T09:00", calendar="Work")


async def test_edit_changes_the_fields_named():
    event = FakeEvent("evt-1", "Dentist", 100.0, 200.0, alarms=(FakeAlarm(minutes=15),))
    store = FakeStore(events=(event,))
    book, door = make_book(store)
    record = await book.edit("evt-1", title="Dentist visit", notes="Form", alarms_min=[5])
    saved, span = store.saved[0]
    assert saved.title() == "Dentist visit"
    assert saved.notes() == "Form"
    assert [alarm.relativeOffset() for alarm in saved.alarms()] == [-300.0]
    assert span == 0
    assert record.title == "Dentist visit"
    assert door.calls == [("edit", True)]


async def test_edit_moves_the_event_to_the_calendar_named():
    event = FakeEvent("evt-1", "Dentist", 100.0, 200.0)
    home = FakeCalendar("Home")
    work = FakeCalendar("Work", "Google")
    store = FakeStore(calendars=(home, work), default=home, events=(event,))
    book, _ = make_book(store)
    await book.edit("evt-1", calendar="Work", account="Google")
    assert event.calendar() is work


async def test_clear_recurrence_removes_the_rules():
    event = FakeEvent("evt-1", "Standup", 100.0, 200.0)
    event.addRecurrenceRule_(FakeRule(Recurrence(frequency="daily")))
    store = FakeStore(events=(event,))
    book, _ = make_book(store)
    await book.edit("evt-1", clear_recurrence=True)
    assert event.recurrenceRules() == []
    assert event.hasRecurrenceRules() is False


async def test_an_unknown_event_identifier_raises():
    book, _ = make_book(FakeStore())
    with pytest.raises(ValueError, match="No event has the identifier evt-9"):
        await book.item("evt-9")


async def test_item_returns_the_event():
    event = FakeEvent("evt-1", "Dentist", 100.0, 200.0)
    book, _ = make_book(FakeStore(events=(event,)))
    record = await book.item("evt-1")
    assert record.event_id == "evt-1"
    assert record.title == "Dentist"


async def test_delete_removes_the_occurrence_and_names_it():
    event = FakeEvent("evt-1", "Dentist", 100.0, 200.0, calendar=FakeCalendar("Home"))
    store = FakeStore(events=(event,))
    book, door = make_book(store)
    line = await book.delete("evt-1")
    assert line == "Dentist, Home"
    assert store.removed == [(event, 0)]
    assert door.calls == [("delete", True)]


async def test_create_uses_the_account_named():
    store = FakeStore(sources=(FakeSource("iCloud"), FakeSource("Google")))
    book, _ = make_book(store)
    line = await book.create("Trips", "Google")
    saved = store.saved_calendars[0]
    assert saved.title() == "Trips"
    assert saved.source().title() == "Google"
    assert line == "Added the calendar Trips in Google."


async def test_create_falls_through_to_the_first_account_that_takes_calendars():
    home = FakeCalendar("Home", "Local")
    store = FakeStore(
        calendars=(home,),
        default=home,
        sources=(FakeSource("Local"), FakeSource("iCloud")),
    )
    store.refusing = {"Local"}
    book, _ = make_book(store)
    line = await book.create("Trips")
    assert line == "Added the calendar Trips in iCloud."
    assert store.saved_calendars[0].source().title() == "iCloud"


async def test_create_in_a_refusing_account_names_the_open_accounts():
    home = FakeCalendar("Home", "Local")
    store = FakeStore(
        calendars=(home,),
        default=home,
        sources=(FakeSource("Local"), FakeSource("iCloud")),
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
    home = FakeCalendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    await book.add(
        "Standup",
        "2026-11-16T09:00",
        alarms_min=[10],
        alarm_kind="sound",
        alarm_sound="Glass",
    )
    saved, _ = store.saved[0]
    assert saved.alarms()[0].relativeOffset() == -600.0
    assert saved.alarms()[0].soundName() == "Glass"


async def test_a_mail_alarm_carries_the_address():
    home = FakeCalendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    await book.add(
        "Standup",
        "2026-11-16T09:00",
        alarms_min=[10],
        alarm_kind="mail",
        alarm_email="denis@example.com",
    )
    saved, _ = store.saved[0]
    assert saved.alarms()[0].relativeOffset() == -600.0
    assert saved.alarms()[0].emailAddress() == "denis@example.com"


async def test_rename_and_remove_the_calendar_named():
    home = FakeCalendar("Home", "iCloud")
    store = FakeStore(calendars=(home,), default=home)
    book, _ = make_book(store)
    assert await book.rename("Home", "House") == "Renamed the calendar Home to House."
    assert home.title() == "House"
    assert await book.remove("House") == "Removed the calendar House."
    assert store.removed_calendars == [home]


async def test_a_failed_save_raises_the_stores_error():
    home = FakeCalendar("Home")
    store = FakeStore(calendars=(home,), default=home)
    store.save_ok = False
    book, _ = make_book(store)
    with pytest.raises(RuntimeError, match="the calendar refused the write"):
        await book.add("Dentist", "2026-11-15T09:00")
