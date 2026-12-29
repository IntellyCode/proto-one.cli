from collections.abc import Callable
from typing import Any, Literal

import EventKit
import Foundation

from jarvis.mac.calendar.calendar_event import CalendarEvent
from jarvis.mac.calendar.event_args import AddEvent, EditEvent, EventFields
from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.event_store import EVENT, EventStore
from jarvis.mac.eventkit_records import (
    account_of,
    build_alarms,
    calendar_info,
    color_hex,
    event_record,
    ns_color,
    ns_date,
    ns_zone,
    rule,
    source_rows,
    structured,
)

AVAILABILITY = {
    "busy": EventKit.EKEventAvailabilityBusy,
    "free": EventKit.EKEventAvailabilityFree,
    "tentative": EventKit.EKEventAvailabilityTentative,
    "unavailable": EventKit.EKEventAvailabilityUnavailable,
}
SPANS = {"this": EventKit.EKSpanThisEvent, "future": EventKit.EKSpanFutureEvents}
SOURCE_REFUSES = EventKit.EKErrorSourceDoesNotAllowCalendarAddDelete
CLOSED_SOURCES = (EventKit.EKSourceTypeSubscribed, EventKit.EKSourceTypeBirthdays)


class CalendarBook:
    """Every Calendar operation through EventKit.

    Calendars with their accounts, events in a range, adding, editing and deleting events, and
    adding, renaming and removing calendars.
    """

    def __init__(self, door: EventStore, parse: Callable[[str], float]):
        self._door = door
        self._parse = parse
        self._refusing: set[str] = set()

    async def calendars(self) -> list[CalendarInfo]:
        """Returns every calendar, by account and title."""
        return await self._door.call(EVENT, "calendars", self._calendars)

    async def sources(self, refresh: bool = False) -> list[tuple[str, str]]:
        """Returns each account as `(title, type)`, after a refresh of them with `refresh`."""
        return await self._door.call(EVENT, "sources", source_rows, self._door.store, refresh)

    async def external(self, external_id: str) -> list[CalendarEvent]:
        """Returns the events that carry the external identifier, by start."""

        def work() -> list[CalendarEvent]:
            items = self._door.store.calendarItemsWithExternalIdentifier_(external_id) or []
            return [
                event_record(item)
                for item in sorted(items, key=lambda item: item.startDate().timeIntervalSince1970())
            ]

        return await self._door.call(EVENT, "external", work)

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

    async def add(self, new: AddEvent) -> CalendarEvent:
        """Saves the event in the calendar named, of `account` when two calendars share the name.

        Its alerts are `alarms_min` before the start, one at each `alarm_at` moment and one on
        arriving at or leaving `alarm_place`, each of `alarm_kind`.
        """
        return await self._door.call(EVENT, "add", self._add, new, write=True)

    async def edit(self, change: EditEvent) -> CalendarEvent:
        """Changes the fields given of the event named and returns it as stored.

        Any of `alarms_min`, `alarm_at` and `alarm_place` replaces the event's whole set of alerts.
        """
        return await self._door.call(EVENT, "edit", self._edit, change, write=True)

    async def item(self, event_id: str, occurrence: str | None = None) -> CalendarEvent:
        """Returns one event, found by identifier or by the start of one occurrence."""
        return await self._door.call(EVENT, "item", self._item, event_id, occurrence)

    async def delete(
        self, event_id: str, occurrence: str | None, span: Literal["this", "future"]
    ) -> str:
        """Removes the event named and returns its title and calendar."""
        return await self._door.call(
            EVENT, "delete", self._delete, event_id, occurrence, span, write=True
        )

    async def create(self, name: str, account: str | None = None, color: str | None = None) -> str:
        """Adds a calendar in the account named, or in the first account that takes new ones.

        The default calendar's account comes first, then iCloud, then a local source, then the
        others; an account that refuses one stays remembered for the run. `color` is a
        `#RRGGBB` code or a colour name.
        """
        return await self._door.call(
            EVENT, "create", self._create, name, account, color, write=True
        )

    async def rename(
        self,
        name: str,
        new_name: str | None = None,
        account: str | None = None,
        color: str | None = None,
    ) -> str:
        """Gives the calendar named its new name, its new colour, or both."""
        return await self._door.call(
            EVENT, "rename", self._rename, name, new_name, account, color, write=True
        )

    async def remove(self, name: str, account: str | None = None) -> str:
        """Removes the calendar named."""
        return await self._door.call(EVENT, "remove", self._remove, name, account, write=True)

    def _calendars(self) -> list[CalendarInfo]:
        default = self._door.store.defaultCalendarForNewEvents()
        rows = [
            calendar_info(calendar, default)
            for calendar in self._door.store.calendarsForEntityType_(EVENT)
        ]
        return sorted(rows, key=lambda row: (row.account, row.title))

    def _default(self) -> Any:
        default = self._door.store.defaultCalendarForNewEvents()
        if default is None:
            raise ValueError(
                "Calendar holds no default calendar; name one with `calendar`, and "
                "calendar_calendars lists them."
            )
        return default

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

    def _check(self, fields: AddEvent | EditEvent):
        """Raises on a moment, zone or rule that reads wrong, ahead of any change."""
        for moment in (fields.start, fields.end, *fields.alarm_at):
            if moment is not None:
                self._parse(moment)
        if fields.time_zone is not None:
            ns_zone(fields.time_zone)
        if fields.recurrence is not None:
            rule(fields.recurrence, self._parse)

    def _add(self, new: AddEvent) -> CalendarEvent:
        self._check(new)
        target = self._calendar(new.calendar, new.account)
        self._writable(target)
        start_ts = self._parse(new.start)
        event = EventKit.EKEvent.eventWithEventStore_(self._door.store)
        event.setTitle_(new.title)
        event.setStartDate_(ns_date(start_ts))
        event.setEndDate_(ns_date(self._end_ts(start_ts, new.end, new.all_day)))
        event.setAllDay_(new.all_day)
        if new.time_zone is not None:
            event.setTimeZone_(ns_zone(new.time_zone))
        event.setLocation_(new.location)
        if new.place is not None:
            event.setStructuredLocation_(structured(new.place))
        event.setNotes_(new.notes)
        event.setCalendar_(target)
        event.setAvailability_(AVAILABILITY[new.availability])
        if new.url:
            event.setURL_(Foundation.NSURL.URLWithString_(new.url))
        for alarm in self._alarms(new):
            event.addAlarm_(alarm)
        if new.recurrence is not None:
            event.addRecurrenceRule_(rule(new.recurrence, self._parse))
        self._save(event, EventKit.EKSpanThisEvent)
        return event_record(event)

    def _edit(self, change: EditEvent) -> CalendarEvent:
        event = self._event(change.event_id, change.occurrence)
        with self._door.editing(event):
            self._writable(event.calendar())
            self._check(change)
            given = change.model_fields_set
            if "title" in given:
                event.setTitle_(change.title)
            if "start" in given:
                event.setStartDate_(ns_date(self._parse(change.start)))
            if "end" in given:
                event.setEndDate_(ns_date(self._parse(change.end)))
            if "all_day" in given:
                event.setAllDay_(change.all_day)
            if "location" in given:
                event.setLocation_(change.location)
            if "notes" in given:
                event.setNotes_(change.notes)
            if "url" in given:
                url = Foundation.NSURL.URLWithString_(change.url) if change.url else None
                event.setURL_(url)
            if "availability" in given:
                event.setAvailability_(AVAILABILITY[change.availability])
            if "time_zone" in given:
                zone = change.time_zone
                event.setTimeZone_(None if zone is None else ns_zone(zone))
            if change.clear_recurrence:
                for existing in list(event.recurrenceRules() or []):
                    event.removeRecurrenceRule_(existing)
            if "recurrence" in given:
                event.setRecurrenceRules_([rule(change.recurrence, self._parse)])
            if "place" in given:
                place = change.place
                event.setStructuredLocation_(None if place is None else structured(place))
            if given & {"alarms_min", "alarm_at", "alarm_place"}:
                for alarm in list(event.alarms() or []):
                    event.removeAlarm_(alarm)
                for alarm in self._alarms(change):
                    event.addAlarm_(alarm)
            if "calendar" in given:
                target = self._calendar(change.calendar, change.account)
                self._writable(target)
                event.setCalendar_(target)
            self._save(event, SPANS[change.span])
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

    def _create(self, name: str, account: str | None, color: str | None) -> str:
        shade = None if color is None else ns_color(color)
        if account is not None:
            source = self._source(account)
            if self._save_calendar(name, source, shade):
                return f"Added the calendar {name} in {source.title()}."
            raise ValueError(
                f"The account {account} refuses new calendars; the accounts that take them or "
                f"are yet untried are {self._open_sources()}."
            )
        for source in self._candidates():
            if self._save_calendar(name, source, shade):
                return f"Added the calendar {name} in {source.title()}."
        names = ", ".join(source.title() for source in self._door.store.sources())
        raise ValueError(f"No account takes new calendars; the accounts are {names or 'none'}.")

    def _candidates(self) -> list[Any]:
        default = self._default().source()
        others = sorted(
            (
                source
                for source in self._door.store.sources()
                if source.sourceType() not in CLOSED_SOURCES and source.title() != default.title()
            ),
            key=_preference,
        )
        return [source for source in [default, *others] if source.title() not in self._refusing]

    def _open_sources(self) -> str:
        return ", ".join(source.title() for source in self._candidates()) or "none"

    def _save_calendar(self, name: str, source: Any, shade: Any) -> bool:
        calendar = EventKit.EKCalendar.calendarForEntityType_eventStore_(EVENT, self._door.store)
        calendar.setTitle_(name)
        calendar.setSource_(source)
        if shade is not None:
            calendar.setColor_(shade)
        ok, error = self._door.store.saveCalendar_commit_error_(calendar, True, None)
        if ok:
            return True
        if error is not None and error.code() == SOURCE_REFUSES:
            self._refusing.add(source.title())
            return False
        raise RuntimeError(str(error))

    def _rename(
        self, name: str, new_name: str | None, account: str | None, color: str | None
    ) -> str:
        if new_name is None and color is None:
            raise ValueError("Give new_name, color or both.")
        calendar = self._calendar(name, account)
        self._writable(calendar)
        if new_name is not None:
            calendar.setTitle_(new_name)
        if color is not None:
            calendar.setColor_(ns_color(color))
        ok, error = self._door.store.saveCalendar_commit_error_(calendar, True, None)
        if not ok:
            raise RuntimeError(str(error))
        if new_name is None:
            return f"The calendar {name} is now {color_hex(calendar.color())}."
        return f"Renamed the calendar {name} to {new_name}."

    def _remove(self, name: str, account: str | None) -> str:
        calendar = self._calendar(name, account)
        self._writable(calendar)
        ok, error = self._door.store.removeCalendar_commit_error_(calendar, True, None)
        if not ok:
            raise RuntimeError(str(error))
        return f"Removed the calendar {name}."

    def _alarms(self, fields: EventFields) -> list[Any]:
        moments = [self._parse(moment) for moment in fields.alarm_at]
        built = build_alarms(fields.alarms_min, moments, fields.alarm_place, fields.alarm_on)
        for alarm in built:
            if fields.alarm_kind == "sound":
                alarm.setSoundName_(fields.alarm_sound)
            if fields.alarm_kind == "mail":
                alarm.setEmailAddress_(fields.alarm_email)
        return built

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
            item
            for item in self._door.store.calendarsForEntityType_(EVENT)
            if account is None or account_of(item) == account
        ]
        if not calendars and account is not None:
            names = ", ".join(source.title() for source in self._door.store.sources())
            raise ValueError(f"No account is named {account}; the accounts are {names or 'none'}.")
        return calendars

    def _calendar(self, name: str, account: str | None) -> Any:
        matches = self._matching(name, account)
        if len(matches) > 1:
            pairs = ", ".join(f"{item.title()} ({account_of(item)})" for item in matches)
            raise ValueError(f"Two calendars are named {name}: {pairs}; give the account.")
        return matches[0]

    def _matching(self, name: str, account: str | None) -> list[Any]:
        matches = [
            item
            for item in self._door.store.calendarsForEntityType_(EVENT)
            if item.title() == name and (account is None or account_of(item) == account)
        ]
        if not matches:
            place = name if account is None else f"{name} in {account}"
            pairs = ", ".join(
                f"{item.title()} ({account_of(item)})"
                for item in self._door.store.calendarsForEntityType_(EVENT)
            )
            raise ValueError(f"No calendar is {place}; the calendars are {pairs or 'none'}.")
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
            item.title()
            for item in self._door.store.calendarsForEntityType_(EVENT)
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


def _preference(source: Any) -> int:
    if source.title() == "iCloud":
        return 0
    if source.sourceType() == EventKit.EKSourceTypeLocal:
        return 1
    return 2
