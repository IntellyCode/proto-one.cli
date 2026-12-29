import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

import AppKit
import EventKit
import Foundation
import objc

from jarvis.mac.calendar.calendar_event import CalendarEvent
from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.place import Place
from jarvis.mac.recurrence import Recurrence
from jarvis.mac.reminders.reminder_item import ReminderItem

PRIORITIES = {"none": 0, "high": 1, "medium": 5, "low": 9}
COLORS = {
    "red": "#FF2968",
    "orange": "#FF9500",
    "yellow": "#FFCC00",
    "green": "#63DA38",
    "blue": "#1BADF8",
    "purple": "#CC73E1",
    "brown": "#A2845E",
    "gray": "#8E8E93",
}
PROXIMITIES = {"arrive": 1, "leave": 2}
SOURCE_TYPES = {
    0: "local",
    1: "exchange",
    2: "caldav",
    3: "mobileme",
    4: "subscribed",
    5: "birthdays",
}
_CALENDAR_TYPES = {0: "local", 1: "caldav", 2: "exchange", 3: "subscription", 4: "birthday"}
_ENTITIES = {1: "events", 2: "reminders"}
_CALENDAR_AVAILABILITIES = {1: "busy", 2: "free", 4: "tentative", 8: "unavailable"}
_ALARM_KINDS = {0: "display", 1: "sound", 2: "procedure", 3: "mail"}
_AVAILABILITIES = {0: "busy", 1: "free", 2: "tentative", 3: "unavailable"}
_STATUSES = {0: "none", 1: "confirmed", 2: "tentative", 3: "cancelled"}
_ROLES = {0: "unknown role", 1: "required", 2: "optional", 3: "chair", 4: "non-participant"}
_REPLIES = {
    0: "unknown reply",
    1: "pending",
    2: "accepted",
    3: "declined",
    4: "tentative",
    5: "delegated",
    6: "completed",
    7: "in process",
}
_FREQUENCIES = {
    "daily": "EKRecurrenceFrequencyDaily",
    "weekly": "EKRecurrenceFrequencyWeekly",
    "monthly": "EKRecurrenceFrequencyMonthly",
    "yearly": "EKRecurrenceFrequencyYearly",
}
_FREQUENCY_NAMES = {
    0: ("daily", "days"),
    1: ("weekly", "weeks"),
    2: ("monthly", "months"),
    3: ("yearly", "years"),
}
_WEEKDAYS = {"sun": 1, "mon": 2, "tue": 3, "wed": 4, "thu": 5, "fri": 6, "sat": 7}
_DAY_NAMES = {number: name for name, number in _WEEKDAYS.items()}
_RECURRENCE_SELECTOR = (
    "initRecurrenceWithFrequency_interval_daysOfTheWeek_daysOfTheMonth_monthsOfTheYear_"
    "weeksOfTheYear_daysOfTheYear_setPositions_end_"
)
_HEX = re.compile(r"#?([0-9a-fA-F]{6})")


def ns_date(ts: float) -> Any:
    """Returns `ts` epoch seconds as an NSDate."""
    return Foundation.NSDate.dateWithTimeIntervalSince1970_(ts)


def epoch(date: Any) -> float:
    """Returns `date` as epoch seconds."""
    return float(date.timeIntervalSince1970())


def due_ts(reminder: Any) -> float | None:
    """Returns the reminder's due time in epoch seconds, or None for an undated reminder."""
    return _components_ts(reminder.dueDateComponents())


def due_components(due: str | None, due_date: str | None) -> Any | None:
    """Returns the due date components of `due` or `due_date`, or None when neither is given."""
    if due is not None and due_date is not None:
        raise ValueError("Give due or due_date, one of them.")
    if due is not None:
        return _components(datetime.fromisoformat(due), timed=True)
    if due_date is not None:
        return _components(datetime.fromisoformat(due_date), timed=False)
    return None


def date_components(text: str) -> Any:
    """Returns the date components of the ISO `text`, with the time when `text` carries one."""
    return _components(datetime.fromisoformat(text), timed="T" in text)


def event_record(event: Any) -> CalendarEvent:
    """Returns the calendar event as a `CalendarEvent`."""
    calendar = event.calendar()
    minutes, moments, places = _alarm_reads(event.alarms() or [])
    organizer = event.organizer()
    return CalendarEvent(
        event_id=str(event.eventIdentifier()),
        title=event.title() or "",
        start_ts=epoch(event.startDate()),
        end_ts=epoch(event.endDate()),
        all_day=bool(event.isAllDay()),
        calendar=calendar.title() if calendar else "",
        location=event.location() or "",
        notes=event.notes() or "",
        recurring=bool(event.hasRecurrenceRules()),
        url=_url(event.URL()),
        availability=_AVAILABILITIES.get(event.availability(), "busy"),
        attendees=[_attendee(participant) for participant in event.attendees() or []],
        alarms_min=minutes,
        status=_STATUSES.get(event.status(), "none"),
        time_zone=_zone_name(event.timeZone()),
        place=_place(event.structuredLocation()),
        alarm_ts=moments,
        alarm_places=places,
        rule=_rule_text(event),
        organizer="" if organizer is None else _participant(organizer),
        attendee_details=[_attendee_detail(person) for person in event.attendees() or []],
        alarm_kinds=[_ALARM_KINDS.get(alarm.type(), "display") for alarm in event.alarms() or []],
        created_ts=_epoch_or_none(event.creationDate()),
        modified_ts=_epoch_or_none(event.lastModifiedDate()),
        external_id=str(event.calendarItemExternalIdentifier() or ""),
        detached=bool(event.isDetached()),
        birthday=bool(event.birthdayContactIdentifier()),
    )


def reminder_record(reminder: Any) -> ReminderItem:
    """Returns the reminder as a `ReminderItem`."""
    calendar = reminder.calendar()
    minutes, moments, places = _alarm_reads(reminder.alarms() or [])
    return ReminderItem(
        reminder_id=str(reminder.calendarItemIdentifier()),
        title=reminder.title() or "",
        due_ts=due_ts(reminder),
        list_name=calendar.title() if calendar else "",
        notes=reminder.notes() or "",
        priority=priority_name(reminder.priority()),
        all_day=_due_all_day(reminder),
        completed=bool(reminder.isCompleted()),
        recurring=bool(reminder.hasRecurrenceRules()),
        url=_url(reminder.URL()),
        start_ts=_components_ts(reminder.startDateComponents()),
        location=reminder.location() or "",
        time_zone=_zone_name(reminder.timeZone()),
        alarm_ts=moments,
        alarms_min=minutes,
        alarm_places=places,
        rule=_rule_text(reminder),
        completed_ts=_epoch_or_none(reminder.completionDate()),
        created_ts=_epoch_or_none(reminder.creationDate()),
        modified_ts=_epoch_or_none(reminder.lastModifiedDate()),
        attendees=[_participant(person) for person in reminder.attendees() or []],
        external_id=str(reminder.calendarItemExternalIdentifier() or ""),
    )


def account_of(calendar: Any) -> str:
    """Returns the name of the account the calendar belongs to, empty without one."""
    source = calendar.source()
    return source.title() if source else ""


def calendar_info(calendar: Any, default: Any) -> CalendarInfo:
    """Returns the calendar as a `CalendarInfo`, with `default` the store's default calendar."""
    return CalendarInfo(
        title=calendar.title(),
        account=account_of(calendar),
        writable=bool(calendar.allowsContentModifications()),
        default=default is not None
        and calendar.calendarIdentifier() == default.calendarIdentifier(),
        color=color_hex(calendar.color()),
        kind=_CALENDAR_TYPES.get(calendar.type(), "local"),
        subscribed=bool(calendar.isSubscribed()),
        immutable=bool(calendar.isImmutable()),
        entities=_flags(calendar.allowedEntityTypes(), _ENTITIES),
        availabilities=_flags(calendar.supportedEventAvailabilities(), _CALENDAR_AVAILABILITIES),
    )


def source_rows(store: Any, refresh: bool) -> list[tuple[str, str]]:
    """Returns each account of the store as `(title, type)`, refreshed first with `refresh`."""
    if refresh:
        store.refreshSourcesIfNecessary()
    return sorted(
        (str(source.title()), SOURCE_TYPES.get(source.sourceType(), "other"))
        for source in store.sources()
    )


def rule(recurrence: Recurrence, parse: Callable[[str], float]) -> Any:
    """Returns the recurrence as an EKRecurrenceRule."""
    if recurrence.count is not None and recurrence.until is not None:
        raise ValueError("Give count or until, one of them.")
    end = None
    if recurrence.count is not None:
        end = EventKit.EKRecurrenceEnd.recurrenceEndWithOccurrenceCount_(recurrence.count)
    elif recurrence.until is not None:
        until = ns_date(parse(recurrence.until))
        end = EventKit.EKRecurrenceEnd.recurrenceEndWithEndDate_(until)
    days = [_day_of_week(day) for day in recurrence.weekdays]
    build = getattr(EventKit.EKRecurrenceRule.alloc(), _RECURRENCE_SELECTOR)
    return build(
        getattr(EventKit, _FREQUENCIES[recurrence.frequency]),
        recurrence.interval,
        days or None,
        recurrence.days_of_month or None,
        recurrence.months or None,
        recurrence.weeks_of_year or None,
        recurrence.days_of_year or None,
        recurrence.set_positions or None,
        end,
    )


def describe(ek_rule: Any) -> str:
    """Returns the EKRecurrenceRule as one line, in the words the recurrence schema uses."""
    once, many = _FREQUENCY_NAMES[ek_rule.frequency()]
    interval = ek_rule.interval()
    parts = [once if interval == 1 else f"every {interval} {many}"]
    days = [
        f"{day.weekNumber() or ''}{_DAY_NAMES[day.dayOfTheWeek()]}"
        for day in ek_rule.daysOfTheWeek() or []
    ]
    for label, values in (
        ("on", days),
        ("days of month", list(ek_rule.daysOfTheMonth() or [])),
        ("months", list(ek_rule.monthsOfTheYear() or [])),
        ("weeks of year", list(ek_rule.weeksOfTheYear() or [])),
        ("days of year", list(ek_rule.daysOfTheYear() or [])),
        ("set positions", list(ek_rule.setPositions() or [])),
    ):
        if values:
            parts.append(f"{label} {' '.join(str(value) for value in values)}")
    end = ek_rule.recurrenceEnd()
    if end is not None and end.endDate() is not None:
        parts.append(f"until {datetime.fromtimestamp(epoch(end.endDate())).date().isoformat()}")
    elif end is not None:
        parts.append(f"{end.occurrenceCount()} times")
    return ", ".join(parts)


def structured(place: Place) -> Any:
    """Returns the place as an EKStructuredLocation with its coordinates and radius."""
    location = EventKit.EKStructuredLocation.locationWithTitle_(place.title)
    location.setGeoLocation_(
        objc.lookUpClass("CLLocation").alloc().initWithLatitude_longitude_(place.lat, place.lon)
    )
    if place.radius_m is not None:
        location.setRadius_(place.radius_m)
    return location


def build_alarms(
    minutes: list[int],
    moments: list[float],
    place: Place | None,
    on: str,
) -> list[Any]:
    """Returns the EKAlarms of minutes before the start, of epoch moments and of a place."""
    built = [EventKit.EKAlarm.alarmWithRelativeOffset_(-60.0 * value) for value in minutes]
    built += [EventKit.EKAlarm.alarmWithAbsoluteDate_(ns_date(ts)) for ts in moments]
    if place is not None:
        alarm = EventKit.EKAlarm.alarmWithRelativeOffset_(0.0)
        alarm.setStructuredLocation_(structured(place))
        alarm.setProximity_(PROXIMITIES[on])
        built.append(alarm)
    return built


def ns_color(text: str) -> Any:
    """Returns the NSColor of a `#RRGGBB` code or of a name in `COLORS`."""
    match = _HEX.fullmatch(COLORS.get(text.strip().lower(), text.strip()))
    if match is None:
        raise ValueError(
            f"A colour is a code such as '#1BADF8' or one of {', '.join(COLORS)}; {text} is "
            "neither."
        )
    value = int(match[1], 16)
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(
        (value >> 16) / 255.0, ((value >> 8) & 0xFF) / 255.0, (value & 0xFF) / 255.0, 1.0
    )


def color_hex(value: Any) -> str:
    """Returns the NSColor as a `#RRGGBB` code in sRGB."""
    srgb = value.colorUsingColorSpace_(AppKit.NSColorSpace.sRGBColorSpace())
    channels = (srgb.redComponent(), srgb.greenComponent(), srgb.blueComponent())
    return "#" + "".join(f"{round(channel * 255):02X}" for channel in channels)


def ns_zone(name: str) -> Any:
    """Returns the NSTimeZone of the IANA name, for example 'Europe/Berlin'."""
    found = Foundation.NSTimeZone.timeZoneWithName_(name)
    if found is None:
        raise ValueError(f"{name} is no time zone; give an IANA name such as 'Europe/Berlin'.")
    return found


def priority_name(value: int) -> str:
    """Returns the priority name of the EventKit value: 0 none, 1-4 high, 5 medium, 6-9 low."""
    if value == 0:
        return "none"
    if value <= 4:
        return "high"
    if value == 5:
        return "medium"
    return "low"


def _day_of_week(text: str) -> Any:
    position, name = text[:-3], text[-3:]
    if position:
        return EventKit.EKRecurrenceDayOfWeek.dayOfWeek_weekNumber_(_WEEKDAYS[name], int(position))
    return EventKit.EKRecurrenceDayOfWeek.dayOfWeek_(_WEEKDAYS[name])


def _components(moment: datetime, timed: bool) -> Any:
    components = Foundation.NSDateComponents.alloc().init()
    components.setYear_(moment.year)
    components.setMonth_(moment.month)
    components.setDay_(moment.day)
    if timed:
        components.setHour_(moment.hour)
        components.setMinute_(moment.minute)
    return components


def _components_ts(components: Any) -> float | None:
    if components is None:
        return None
    return epoch(Foundation.NSCalendar.currentCalendar().dateFromComponents_(components))


def _alarm_reads(items: list[Any]) -> tuple[list[int], list[float], list[str]]:
    minutes: list[int] = []
    moments: list[float] = []
    places: list[str] = []
    for alarm in items:
        location = alarm.structuredLocation()
        if location is not None:
            on = "leave" if alarm.proximity() == PROXIMITIES["leave"] else "arrive"
            places.append(f"{on} {location.title()}")
        elif alarm.absoluteDate() is not None:
            moments.append(epoch(alarm.absoluteDate()))
        else:
            minutes.append(round(-alarm.relativeOffset() / 60))
    return minutes, moments, places


def _place(location: Any) -> Place | None:
    if location is None or location.geoLocation() is None:
        return None
    lat, lon = location.geoLocation().coordinate()
    radius = float(location.radius())
    given = {"radius_m": radius} if radius else {}
    return Place(title=location.title() or "", lat=lat, lon=lon, **given)


def _rule_text(item: Any) -> str:
    rules = item.recurrenceRules() or []
    return describe(rules[0]) if rules else ""


def _epoch_or_none(date: Any) -> float | None:
    return None if date is None else epoch(date)


def _flags(mask: int, names: dict[int, str]) -> list[Any]:
    return [name for bit, name in names.items() if mask & bit]


def _zone_name(time_zone: Any) -> str:
    return "" if time_zone is None else str(time_zone.name())


def _due_all_day(reminder: Any) -> bool:
    components = reminder.dueDateComponents()
    return components is not None and components.hour() == Foundation.NSUndefinedDateComponent


def _url(url: Any) -> str:
    return url.absoluteString() if url else ""


def _attendee(participant: Any) -> str:
    if participant.name():
        return str(participant.name())
    url = participant.URL()
    return _url(url).removeprefix("mailto:")


def _participant(participant: Any) -> str:
    address = _url(participant.URL()).removeprefix("mailto:")
    if participant.name() and address:
        return f"{participant.name()} <{address}>"
    return str(participant.name() or address)


def _attendee_detail(participant: Any) -> str:
    you = ", you" if participant.isCurrentUser() else ""
    role = _ROLES.get(participant.participantRole(), "unknown role")
    reply = _REPLIES.get(participant.participantStatus(), "unknown reply")
    return f"{_participant(participant)} {role}, {reply}{you}"
