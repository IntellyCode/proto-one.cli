from collections.abc import Callable
from typing import Any, Literal

import EventKit
import Foundation

from jarvis.mac.calendar_event import CalendarEvent
from jarvis.mac.event_store import EVENT, EventStore
from jarvis.mac.eventkit_records import event_record, ns_date, rule
from jarvis.mac.recurrence import Recurrence

AVAILABILITY = {
    "busy": EventKit.EKEventAvailabilityBusy,
    "free": EventKit.EKEventAvailabilityFree,
    "tentative": EventKit.EKEventAvailabilityTentative,
    "unavailable": EventKit.EKEventAvailabilityUnavailable,
}
SPANS = {"this": EventKit.EKSpanThisEvent, "future": EventKit.EKSpanFutureEvents}
DEFAULT_SOUND = "Basso"
SOURCE_REFUSES = EventKit.EKErrorSourceDoesNotAllowCalendarAddDelete
CLOSED_SOURCES = (EventKit.EKSourceTypeSubscribed, EventKit.EKSourceTypeBirthdays)
MAIN_CALENDARS = ("calendar", "home", "personal")
CHANGE_KEYS = {
    "title",
    "start",
    "end",
    "all_day",
    "location",
    "notes",
    "url",
    "availability",
    "alarms_min",
    "recurrence",
    "clear_recurrence",
}


class CalendarBook:
    """Every Calendar operation through EventKit.

    Calendars with their accounts, events in a range, adding, editing and deleting events, and
    adding, renaming and removing calendars.
    """

    def __init__(self, door: EventStore, parse: Callable[[str], float]):
        self._door = door
        self._parse = parse
        self._refusing: set[str] = set()

    async def calendars(self) -> list[tuple[str, str, bool, bool]]:
        """Returns each calendar's title, account, writability and default mark, by account."""
        return await self._door.call(EVENT, "calendars", self._calendars)

    async def events(
        self,
        start_ts: float,
        end_ts: float,
        calendar: str | None = None,
        account: str | None = None,
    ) -> list[CalendarEvent]:
        """Returns the events between two moments, by start, of one calendar or one account."""
        return await self._door.call(
            EVENT, "events", self._events, start_ts, end_ts, calendar, account
        )

    async def add(
        self,
        title: str,
        start: str,
        end: str | None = None,
        all_day: bool = False,
        calendar: str | None = None,
        account: str | None = None,
        location: str = "",
        notes: str = "",
        url: str = "",
        availability: str = "busy",
        alarms_min: list[int] | None = None,
        alarm_kind: str = "display",
        alarm_sound: str = DEFAULT_SOUND,
        alarm_email: str = "",
        recurrence: Recurrence | None = None,
    ) -> CalendarEvent:
        """Saves one event in the calendar named, else in the account's default calendar.

        A call with only `title` and `start` uses the default calendar.
        """
        return await self._save_new(
            title, start, end, all_day, calendar, account, location, notes, url,
            availability, alarms_min, alarm_kind, alarm_sound, alarm_email, recurrence,
        )

    async def edit(
        self,
        event_id: str,
        occurrence: str | None = None,
        span: Literal["this", "future"] = "this",
        **changes: Any,
    ) -> CalendarEvent:
        """Changes the event named and returns it as stored; `span` future changes later ones."""
        return await self._door.call(
            EVENT, "edit", self._edit, event_id, occurrence, span, changes, write=True
        )

    async def item(self, event_id: str, occurrence: str | None = None) -> CalendarEvent:
        """Returns one event, found by identifier or by the start of one occurrence."""
        return await self._door.call(EVENT, "item", self._item, event_id, occurrence)

    async def delete(
        self,
        event_id: str,
        occurrence: str | None = None,
        span: Literal["this", "future"] = "this",
    ) -> str:
        """Removes the event named and returns its title and calendar."""
        return await self._door.call(
            EVENT, "delete", self._delete, event_id, occurrence, span, write=True
        )

    async def create(self, name: str, account: str | None = None) -> str:
        """Adds a calendar in the account named, or in the first account that takes new ones.

        The default calendar's account comes first, then iCloud, then a local source, then the
        others; an account that refuses one stays remembered for the run.
        """
        return await self._door.call(EVENT, "create", self._create, name, account, write=True)

    async def rename(self, name: str, new_name: str, account: str | None = None) -> str:
        """Renames the calendar named."""
        return await self._door.call(
            EVENT, "rename", self._rename, name, new_name, account, write=True
        )

    async def remove(self, name: str, account: str | None = None) -> str:
        """Removes the calendar named."""
        return await self._door.call(EVENT, "remove", self._remove, name, account, write=True)

    def _calendars(self) -> list[tuple[str, str, bool, bool]]:
        default = self._door.store.defaultCalendarForNewEvents()
        calendars = self._door.store.calendarsForEntityType_(EVENT)
        rows = [
            (
                calendar.title(),
                _account(calendar),
                bool(calendar.allowsContentModifications()),
                default is not None
                and calendar.calendarIdentifier() == default.calendarIdentifier(),
            )
            for calendar in calendars
        ]
        return sorted(rows, key=lambda row: (row[1], row[0]))

    def _default(self) -> Any:
        default = self._door.store.defaultCalendarForNewEvents()
        if default is None:
            raise ValueError(
                "Calendar holds no default calendar; name one with `calendar`, and "
                "calendar_calendars lists them."
            )
        return default

    def _account_default(self, account: str) -> Any:
        calendars = self._filter_calendars(None, account)
        default = self._door.store.defaultCalendarForNewEvents()
        if default is not None and _account(default) == account:
            return default
        writable = [item for item in calendars if item.allowsContentModifications()]
        for title in MAIN_CALENDARS:
            match = next((item for item in writable if item.title().casefold() == title), None)
            if match is not None:
                return match
        names = ", ".join(item.title() for item in writable) or "none"
        raise ValueError(
            f"{account} has no main calendar; its writable calendars are {names}. "
            "Ask which one and pass it as calendar."
        )

    def _events(
        self,
        start_ts: float,
        end_ts: float,
        calendar: str | None,
        account: str | None,
    ) -> list[CalendarEvent]:
        calendars = self._filter_calendars(calendar, account)
        predicate = self._door.store.predicateForEventsWithStartDate_endDate_calendars_(
            ns_date(start_ts), ns_date(end_ts), calendars
        )
        events = sorted(
            self._door.store.eventsMatchingPredicate_(predicate),
            key=lambda event: event.startDate().timeIntervalSince1970(),
        )
        return [event_record(event) for event in events]

    def _check_add(
        self,
        start: str,
        end: str | None,
        all_day: bool,
        availability: str,
        alarms_min: list[int],
        alarm_kind: str,
        alarm_email: str,
        recurrence: Recurrence | None,
    ):
        start_ts = self._parse(start)
        self._end_ts(start_ts, end, all_day)
        _availability(availability)
        _alarm_inputs(alarms_min, alarm_kind, alarm_email)
        if recurrence is not None:
            rule(recurrence, self._parse)

    async def _save_new(
        self,
        title: str,
        start: str,
        end: str | None,
        all_day: bool,
        calendar: str | None,
        account: str | None,
        location: str,
        notes: str,
        url: str,
        availability: str,
        alarms_min: list[int] | None,
        alarm_kind: str,
        alarm_sound: str,
        alarm_email: str,
        recurrence: Recurrence | None,
    ) -> CalendarEvent:
        return await self._door.call(
            EVENT,
            "add",
            self._add,
            title,
            start,
            end,
            all_day,
            calendar,
            account,
            location,
            notes,
            url,
            availability,
            alarms_min or [],
            alarm_kind,
            alarm_sound,
            alarm_email,
            recurrence,
            write=True,
        )

    def _add(
        self,
        title: str,
        start: str,
        end: str | None,
        all_day: bool,
        calendar: str | None,
        account: str | None,
        location: str,
        notes: str,
        url: str,
        availability: str,
        alarms_min: list[int],
        alarm_kind: str,
        alarm_sound: str,
        alarm_email: str,
        recurrence: Recurrence | None,
    ) -> CalendarEvent:
        self._check_add(
            start, end, all_day, availability, alarms_min, alarm_kind, alarm_email, recurrence
        )
        if calendar is not None:
            target = self._calendar(calendar, account)
        elif account is not None:
            target = self._account_default(account)
        else:
            target = self._default()
        self._writable(target)
        start_ts = self._parse(start)
        event = EventKit.EKEvent.eventWithEventStore_(self._door.store)
        event.setTitle_(title)
        event.setStartDate_(ns_date(start_ts))
        event.setEndDate_(ns_date(self._end_ts(start_ts, end, all_day)))
        event.setAllDay_(all_day)
        event.setLocation_(location)
        event.setNotes_(notes)
        event.setCalendar_(target)
        event.setAvailability_(AVAILABILITY[availability])
        if url:
            event.setURL_(Foundation.NSURL.URLWithString_(url))
        for minutes in alarms_min:
            event.addAlarm_(self._alarm(minutes, alarm_kind, alarm_sound, alarm_email))
        if recurrence is not None:
            event.addRecurrenceRule_(rule(recurrence, self._parse))
        self._save(event, EventKit.EKSpanThisEvent)
        return event_record(event)

    def _check_changes(self, changes: dict[str, Any], kind: str, email: str):
        for key in changes:
            if key not in CHANGE_KEYS:
                raise ValueError(f"Unknown change to an event: {key}.")
        if "start" in changes:
            self._parse(changes["start"])
        if "end" in changes:
            self._parse(changes["end"])
        if "availability" in changes:
            _availability(changes["availability"])
        _alarm_inputs(changes.get("alarms_min", []), kind, email)
        if "recurrence" in changes:
            rule(changes["recurrence"], self._parse)

    def _edit(
        self,
        event_id: str,
        occurrence: str | None,
        span: str,
        changes: dict[str, Any],
    ) -> CalendarEvent:
        event = self._event(event_id, occurrence)
        self._writable(event.calendar())
        calendar_name = changes.pop("calendar", None)
        account = changes.pop("account", None)
        kind = changes.pop("alarm_kind", "display")
        sound = changes.pop("alarm_sound", DEFAULT_SOUND)
        email = changes.pop("alarm_email", "")
        self._check_changes(changes, kind, email)
        for key, value in changes.items():
            self._change(event, key, value, kind, sound, email)
        if calendar_name is not None:
            target = self._calendar(calendar_name, account)
            self._writable(target)
            event.setCalendar_(target)
        self._save(event, SPANS[span])
        return event_record(event)

    def _item(self, event_id: str, occurrence: str | None) -> CalendarEvent:
        return event_record(self._event(event_id, occurrence))

    def _delete(self, event_id: str, occurrence: str | None, span: str) -> str:
        event = self._event(event_id, occurrence)
        calendar = event.calendar()
        self._writable(calendar)
        line = f"{event.title()}, {calendar.title() if calendar else ''}"
        ok, error = self._door.store.removeEvent_span_error_(event, SPANS[span], None)
        if not ok:
            raise RuntimeError(str(error))
        return line

    def _create(self, name: str, account: str | None) -> str:
        if account is not None:
            source = self._source(account)
            if self._save_calendar(name, source):
                return f"Added the calendar {name} in {source.title()}."
            raise ValueError(
                f"The account {account} refuses new calendars; the accounts that take them or "
                f"are yet untried are {self._open_sources()}."
            )
        for source in self._candidates():
            if self._save_calendar(name, source):
                return f"Added the calendar {name} in {source.title()}."
        names = ", ".join(source.title() for source in self._door.store.sources())
        raise ValueError(f"No account takes new calendars; the accounts are {names or 'none'}.")

    def _candidates(self) -> list[Any]:
        default = self._default().source()
        others = sorted(
            (
                source
                for source in self._door.store.sources()
                if source.sourceType() not in CLOSED_SOURCES
                and source.title() != default.title()
            ),
            key=_preference,
        )
        return [source for source in [default, *others] if source.title() not in self._refusing]

    def _open_sources(self) -> str:
        return ", ".join(source.title() for source in self._candidates()) or "none"

    def _save_calendar(self, name: str, source: Any) -> bool:
        calendar = EventKit.EKCalendar.calendarForEntityType_eventStore_(EVENT, self._door.store)
        calendar.setTitle_(name)
        calendar.setSource_(source)
        ok, error = self._door.store.saveCalendar_commit_error_(calendar, True, None)
        if ok:
            return True
        if error is not None and error.code() == SOURCE_REFUSES:
            self._refusing.add(source.title())
            return False
        raise RuntimeError(str(error))

    def _rename(self, name: str, new_name: str, account: str | None) -> str:
        calendar = self._calendar(name, account)
        self._writable(calendar)
        calendar.setTitle_(new_name)
        ok, error = self._door.store.saveCalendar_commit_error_(calendar, True, None)
        if not ok:
            raise RuntimeError(str(error))
        return f"Renamed the calendar {name} to {new_name}."

    def _remove(self, name: str, account: str | None) -> str:
        calendar = self._calendar(name, account)
        self._writable(calendar)
        ok, error = self._door.store.removeCalendar_commit_error_(calendar, True, None)
        if not ok:
            raise RuntimeError(str(error))
        return f"Removed the calendar {name}."

    def _alarm(self, minutes: int, kind: str, sound: str, email: str) -> Any:
        alarm = EventKit.EKAlarm.alarmWithRelativeOffset_(-60.0 * minutes)
        if kind == "sound":
            alarm.setSoundName_(sound)
        if kind == "mail":
            alarm.setEmailAddress_(email)
        return alarm

    def _change(
        self,
        event: Any,
        key: str,
        value: Any,
        kind: str = "display",
        sound: str = DEFAULT_SOUND,
        email: str = "",
    ):
        if key == "title":
            event.setTitle_(value)
        elif key == "start":
            event.setStartDate_(ns_date(self._parse(value)))
        elif key == "end":
            event.setEndDate_(ns_date(self._parse(value)))
        elif key == "all_day":
            event.setAllDay_(value)
        elif key == "location":
            event.setLocation_(value)
        elif key == "notes":
            event.setNotes_(value)
        elif key == "url":
            event.setURL_(Foundation.NSURL.URLWithString_(value) if value else None)
        elif key == "availability":
            event.setAvailability_(AVAILABILITY[value])
        elif key == "alarms_min":
            for alarm in list(event.alarms() or []):
                event.removeAlarm_(alarm)
            for minutes in value:
                event.addAlarm_(self._alarm(minutes, kind, sound, email))
        elif key == "recurrence":
            event.addRecurrenceRule_(rule(value, self._parse))
        elif key == "clear_recurrence":
            if value:
                for existing in list(event.recurrenceRules() or []):
                    event.removeRecurrenceRule_(existing)
        else:
            raise ValueError(f"Unknown change to an event: {key}.")

    def _event(self, event_id: str, occurrence: str | None) -> Any:
        if occurrence is None:
            event = self._door.store.eventWithIdentifier_(event_id)
        else:
            occurrence_ts = self._parse(occurrence)
            predicate = self._door.store.predicateForEventsWithStartDate_endDate_calendars_(
                ns_date(occurrence_ts - 60.0), ns_date(occurrence_ts + 60.0), None
            )
            event = next(
                (
                    candidate
                    for candidate in self._door.store.eventsMatchingPredicate_(predicate)
                    if candidate.eventIdentifier() == event_id
                ),
                None,
            )
        if event is None:
            raise ValueError(f"No event has the identifier {event_id}.")
        return event

    def _filter_calendars(self, calendar: str | None, account: str | None) -> list[Any]:
        if calendar is not None:
            return [self._calendar(calendar, account)]
        calendars = [
            item for item in self._door.store.calendarsForEntityType_(EVENT)
            if account is None or _account(item) == account
        ]
        if not calendars and account is not None:
            names = ", ".join(source.title() for source in self._door.store.sources())
            raise ValueError(f"No account is named {account}; the accounts are {names or 'none'}.")
        return calendars

    def _calendar(self, name: str, account: str | None) -> Any:
        matches = self._matching(name, account)
        if len(matches) > 1:
            pairs = ", ".join(f"{item.title()} ({_account(item)})" for item in matches)
            raise ValueError(f"Two calendars are named {name}: {pairs}; give the account.")
        return matches[0]

    def _matching(self, name: str, account: str | None) -> list[Any]:
        matches = [
            item for item in self._door.store.calendarsForEntityType_(EVENT)
            if item.title() == name and (account is None or _account(item) == account)
        ]
        if not matches:
            titles = ", ".join(
                item.title() for item in self._door.store.calendarsForEntityType_(EVENT)
            )
            raise ValueError(f"No calendar is named {name}; the calendars are {titles or 'none'}.")
        return matches

    def _source(self, account: str) -> Any:
        sources = self._door.store.sources()
        for source in sources:
            if source.title() == account:
                return source
        names = ", ".join(source.title() for source in sources)
        raise ValueError(f"No account is named {account}; the accounts are {names or 'none'}.")

    def _writable(self, calendar: Any):
        if calendar.allowsContentModifications():
            return
        writable = ", ".join(
            item.title() for item in self._door.store.calendarsForEntityType_(EVENT)
            if item.allowsContentModifications()
        )
        raise ValueError(
            f"The calendar {calendar.title()} is read-only; the writable calendars are "
            f"{writable or 'none'}."
        )

    def _save(self, event: Any, span: int):
        ok, error = self._door.store.saveEvent_span_error_(event, span, None)
        if not ok:
            raise RuntimeError(str(error))

    def _end_ts(self, start_ts: float, end: str | None, all_day: bool) -> float:
        if end is not None:
            return self._parse(end)
        return start_ts if all_day else start_ts + 3600.0


def _account(calendar: Any) -> str:
    source = calendar.source()
    return source.title() if source else ""


def _availability(name: str):
    if name not in AVAILABILITY:
        raise ValueError(
            f"Availability is one of {', '.join(AVAILABILITY)}; {name} is none of them."
        )


def _alarm_inputs(alarms_min: list[int], kind: str, email: str):
    if kind not in ("display", "sound", "mail"):
        raise ValueError("Alert kind is display, sound or mail.")
    if kind == "mail" and alarms_min and not email:
        raise ValueError("Mail alerts need alarm_email, the address that receives them.")


def _preference(source: Any) -> int:
    if source.title() == "iCloud":
        return 0
    if source.sourceType() == EventKit.EKSourceTypeLocal:
        return 1
    return 2
