# ruff: noqa: D101, D102, N802
"""The EventKit store and objects the Calendar and Reminders tools write to, as fakes.

`install(monkeypatch)` puts them in place of the real classes and returns the `FakeStore`, whose
`log` lists every value set and every save, in order.
"""

from datetime import datetime
from types import SimpleNamespace
from typing import Any

import EventKit
import Foundation
import objc

from jarvis.mac import event_store
from jarvis.mac.eventkit_records import color_hex, ns_color

EVENT = EventKit.EKEntityTypeEvent


def show(value: Any) -> str:
    """Returns a value an EventKit setter takes as short text."""
    if isinstance(value, (Written, Source)):
        return repr(value)
    if isinstance(value, Foundation.NSDateComponents):
        day = f"{value.year()}-{value.month():02d}-{value.day():02d}"
        if value.hour() == Foundation.NSUndefinedDateComponent:
            return day
        return f"{day}T{value.hour():02d}:{value.minute():02d}"
    if hasattr(value, "timeIntervalSince1970"):
        return f"{datetime.fromtimestamp(value.timeIntervalSince1970()):%Y-%m-%dT%H:%M}"
    if hasattr(value, "secondsFromGMT"):
        return str(value.name())
    if hasattr(value, "absoluteString"):
        return str(value.absoluteString())
    if hasattr(value, "redComponent") or hasattr(value, "colorUsingColorSpace_"):
        return color_hex(value)
    if isinstance(value, list):
        return f"[{', '.join(show(item) for item in value)}]"
    return repr(value)


class Written:
    """An EventKit object that logs every value set and answers it back."""

    def __init__(self, log: list[str], **held: Any):
        self.log = log
        self.held = held

    def __getattr__(self, name: str) -> Any:
        if name.startswith("set") and name.endswith("_"):
            return lambda value: self._set(name[3:-1], value)
        key = name.removeprefix("is")
        return lambda: self.held.get(key[:1].upper() + key[1:])

    def __repr__(self) -> str:
        return f"{self.held.get('Title')} ({self.held.get('Source').title()})"

    def _set(self, key: str, value: Any):
        self.held[key] = value
        self.log.append(f"{key} {show(value)}")


class Item(Written):
    """An event or a reminder, with its alerts and repeat rules."""

    def alarms(self) -> list[Any]:
        return list(self.held.get("Alarms", []))

    def addAlarm_(self, alarm: Any):
        self.held["Alarms"] = [*self.alarms(), alarm]
        self.log.append(f"add {alarm!r}")

    def removeAlarm_(self, alarm: Any):
        self.held["Alarms"] = [item for item in self.alarms() if item is not alarm]
        self.log.append(f"remove {alarm!r}")

    def recurrenceRules(self) -> list[Any]:
        return list(self.held.get("RecurrenceRules") or [])

    def hasRecurrenceRules(self) -> bool:
        return bool(self.recurrenceRules())

    def addRecurrenceRule_(self, rule: Any):
        self.held["RecurrenceRules"] = [*self.recurrenceRules(), rule]
        self.log.append(f"add {rule!r}")

    def removeRecurrenceRule_(self, rule: Any):
        self.held["RecurrenceRules"] = [r for r in self.recurrenceRules() if r is not rule]
        self.log.append(f"remove {rule!r}")

    def setStartDateComponents_(self, value: Any):
        """Sets the start; EventKit drops the due date with it, so the book restores it."""
        self._set("StartDateComponents", value)
        self.held.pop("DueDateComponents", None)

    def startDate(self) -> Any:
        return self.held.get("StartDate")


class Alarm:
    """One alert."""

    def __init__(self, offset: float = 0.0, date: Any = None):
        self._offset, self._date = offset, date
        self._sound = self._email = self._place = None
        self._proximity = 0

    def __repr__(self) -> str:
        when = f"at {show(self._date)}" if self._date is not None else f"offset {self._offset:g}"
        parts = [when]
        if self._place is not None:
            parts.append(f"{self._proximity} of {self._place!r}")
        if self._sound is not None:
            parts.append(f"sound {self._sound}")
        if self._email is not None:
            parts.append(f"email {self._email}")
        return f"alarm({', '.join(parts)})"

    def setSoundName_(self, sound: str):
        self._sound = sound

    def setEmailAddress_(self, email: str):
        self._email = email

    def setStructuredLocation_(self, place: Any):
        self._place = place

    def setProximity_(self, proximity: int):
        self._proximity = proximity

    def structuredLocation(self) -> Any:
        return self._place

    def proximity(self) -> int:
        return self._proximity

    def absoluteDate(self) -> Any:
        return self._date

    def relativeOffset(self) -> float:
        return self._offset

    def type(self) -> int:
        return 0


class Location:
    """A structured location."""

    def __init__(self, title: str):
        self._title, self._geo, self._radius = title, None, 0.0

    def __repr__(self) -> str:
        lat, lon = self._geo.coordinate()
        return f"place({self._title}, {lat:g}, {lon:g}, {self._radius:g})"

    def title(self) -> str:
        return self._title

    def setGeoLocation_(self, geo: Any):
        self._geo = geo

    def geoLocation(self) -> Any:
        return self._geo

    def setRadius_(self, radius: float):
        self._radius = radius

    def radius(self) -> float:
        return self._radius


class Geo:
    """A `CLLocation`."""

    @classmethod
    def alloc(cls) -> "Geo":
        return cls()

    def initWithLatitude_longitude_(self, lat: float, lon: float) -> "Geo":
        self._point = (lat, lon)
        return self

    def coordinate(self) -> tuple[float, float]:
        return self._point


class Rule:
    """A recurrence rule, built by the long initialiser."""

    @classmethod
    def alloc(cls) -> "Rule":
        return cls()

    def __getattr__(self, name: str) -> Any:
        if not name.startswith("initRecurrence"):
            raise AttributeError(name)

        def build(*values: Any) -> "Rule":
            self._values = values
            return self

        return build

    def __repr__(self) -> str:
        frequency, interval, days, *lists, end = self._values
        days = None if days is None else [f"{d.weekNumber()}:{d.dayOfTheWeek()}" for d in days]
        lists = [None if item is None else list(item) for item in lists]
        return f"rule({frequency}, {interval}, {days}, {lists}, {end!r})"

    def frequency(self) -> int:
        return self._values[0]

    def interval(self) -> int:
        return self._values[1]

    def daysOfTheWeek(self) -> Any:
        return self._values[2]

    def daysOfTheMonth(self) -> Any:
        return self._values[3]

    def monthsOfTheYear(self) -> Any:
        return self._values[4]

    def weeksOfTheYear(self) -> Any:
        return self._values[5]

    def daysOfTheYear(self) -> Any:
        return self._values[6]

    def setPositions(self) -> Any:
        return self._values[7]

    def recurrenceEnd(self) -> Any:
        return self._values[8]


class Day:
    def __init__(self, day: int, week: int = 0):
        self._day, self._week = day, week

    def dayOfTheWeek(self) -> int:
        return self._day

    def weekNumber(self) -> int:
        return self._week


class End:
    def __init__(self, date: Any = None, count: int = 0):
        self._date, self._count = date, count

    def __repr__(self) -> str:
        return f"end({show(self._date)}, {self._count})"

    def endDate(self) -> Any:
        return self._date

    def occurrenceCount(self) -> int:
        return self._count


class Source:
    def __init__(self, title: str, kind: int = 2):
        self._title, self._kind = title, kind

    def __repr__(self) -> str:
        return self._title

    def title(self) -> str:
        return self._title

    def sourceType(self) -> int:
        return self._kind


ICLOUD = Source("iCloud")
GOOGLE = Source("Google")


def _date(iso: str) -> Any:
    return Foundation.NSDate.dateWithTimeIntervalSince1970_(datetime.fromisoformat(iso).timestamp())


def _components(*values: int) -> Any:
    components = Foundation.NSDateComponents.alloc().init()
    for setter, value in zip(("Year", "Month", "Day", "Hour", "Minute"), values, strict=False):
        getattr(components, f"set{setter}_")(value)
    return components


class FakeStore:
    """The `EKEventStore`: two calendars and two lists, one event `e1` and one reminder `r1`."""

    def __init__(self):
        self.log: list[str] = []
        self.calendars = [self._calendar("Work", ICLOUD), self._calendar("Home", GOOGLE)]
        self.lists = [self._calendar("Inbox", ICLOUD), self._calendar("Shop", GOOGLE)]
        rule = Rule.alloc().initRecurrenceWith(1, 1, None, None, None, None, None, None, None)
        self.event = Item(
            self.log,
            EventIdentifier="e1",
            Title="Dentist",
            StartDate=_date("2026-11-15T09:00"),
            EndDate=_date("2026-11-15T10:00"),
            Calendar=self.calendars[0],
            Location="Main Street",
            Notes="Bring the card.",
            Availability=0,
            Alarms=[Alarm(-600.0)],
            RecurrenceRules=[rule],
        )
        self.reminder = Item(
            self.log,
            CalendarItemIdentifier="r1",
            Title="Call Kim",
            Calendar=self.lists[0],
            Notes="About the lease.",
            Priority=0,
            DueDateComponents=_components(2026, 11, 15, 17, 0),
            Alarms=[Alarm(0.0, _date("2026-11-15T17:00"))],
            RecurrenceRules=[rule],
        )

    def _calendar(self, title: str, source: Source) -> Written:
        return Written(
            self.log,
            Title=title,
            Source=source,
            Color=ns_color("blue"),
            Type=1,
            AllowedEntityTypes=1,
            SupportedEventAvailabilities=3,
            AllowsContentModifications=True,
            CalendarIdentifier=f"{title}-{source.title()}",
        )

    def calendarsForEntityType_(self, kind: int) -> list[Written]:
        return self.calendars if kind == EVENT else self.lists

    def defaultCalendarForNewEvents(self) -> Written:
        return self.calendars[0]

    def defaultCalendarForNewReminders(self) -> Written:
        return self.lists[0]

    def sources(self) -> list[Source]:
        return [ICLOUD, GOOGLE]

    def eventWithIdentifier_(self, identifier: str) -> Item | None:
        return self.event if identifier == "e1" else None

    def calendarItemWithIdentifier_(self, identifier: str) -> Item | None:
        return self.reminder if identifier == "r1" else None

    def predicateForEventsWithStartDate_endDate_calendars_(self, start, end, calendars):
        self.log.append(f"search {show(start)} to {show(end)}")

    def eventsMatchingPredicate_(self, predicate: Any) -> list[Item]:
        return [self.event]

    def saveEvent_span_error_(self, event: Item, span: int, error: None):
        self.log.append(f"save event, span {span}")
        return True, None

    def removeEvent_span_error_(self, event: Item, span: int, error: None):
        self.log.append(f"remove event, span {span}")
        return True, None

    def saveReminder_commit_error_(self, reminder: Item, commit: bool, error: None):
        self.log.append("save reminder")
        return True, None

    def removeReminder_commit_error_(self, reminder: Item, commit: bool, error: None):
        self.log.append("remove reminder")
        return True, None

    def saveCalendar_commit_error_(self, calendar: Written, commit: bool, error: None):
        self.log.append(f"save calendar {calendar!r}")
        return True, None

    def removeCalendar_commit_error_(self, calendar: Written, commit: bool, error: None):
        self.log.append(f"remove calendar {calendar!r}")
        return True, None


def install(monkeypatch) -> FakeStore:
    """Puts the fake classes in place of EventKit's and returns the store they write to."""
    store = FakeStore()
    real = event_store.EventStore
    monkeypatch.setattr(event_store, "EventStore", lambda: real(store=store, status=lambda kind: 3))
    classes = {
        "EKEvent": SimpleNamespace(
            eventWithEventStore_=lambda s: Item(store.log, EventIdentifier="new")
        ),
        "EKReminder": SimpleNamespace(
            reminderWithEventStore_=lambda s: Item(store.log, CalendarItemIdentifier="new")
        ),
        "EKCalendar": SimpleNamespace(
            calendarForEntityType_eventStore_=lambda kind, s: Written(store.log)
        ),
        "EKAlarm": SimpleNamespace(
            alarmWithRelativeOffset_=Alarm,
            alarmWithAbsoluteDate_=lambda date: Alarm(0.0, date),
        ),
        "EKRecurrenceRule": Rule,
        "EKRecurrenceEnd": SimpleNamespace(
            recurrenceEndWithOccurrenceCount_=lambda count: End(count=count),
            recurrenceEndWithEndDate_=lambda date: End(date),
        ),
        "EKRecurrenceDayOfWeek": SimpleNamespace(dayOfWeek_=Day, dayOfWeek_weekNumber_=Day),
        "EKStructuredLocation": SimpleNamespace(locationWithTitle_=Location),
    }
    for name, fake in classes.items():
        getattr(EventKit, name)
        monkeypatch.setattr(EventKit, name, fake)
    monkeypatch.setattr(objc, "lookUpClass", lambda name: Geo)
    return store
