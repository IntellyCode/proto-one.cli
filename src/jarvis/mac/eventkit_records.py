from collections.abc import Callable
from datetime import datetime
from typing import Any

import EventKit
import Foundation

from jarvis.mac.calendar_event import CalendarEvent
from jarvis.mac.recurrence import Recurrence
from jarvis.mac.reminder_item import ReminderItem

PRIORITIES = {"none": 0, "high": 1, "medium": 5, "low": 9}
_AVAILABILITIES = {0: "busy", 1: "free", 2: "tentative", 3: "unavailable"}
_STATUSES = {0: "none", 1: "confirmed", 2: "tentative", 3: "cancelled"}
_FREQUENCIES = {
    "daily": "EKRecurrenceFrequencyDaily",
    "weekly": "EKRecurrenceFrequencyWeekly",
    "monthly": "EKRecurrenceFrequencyMonthly",
    "yearly": "EKRecurrenceFrequencyYearly",
}
_WEEKDAYS = {"sun": 1, "mon": 2, "tue": 3, "wed": 4, "thu": 5, "fri": 6, "sat": 7}
_RECURRENCE_SELECTOR = (
    "initRecurrenceWithFrequency_interval_daysOfTheWeek_daysOfTheMonth_monthsOfTheYear_"
    "weeksOfTheYear_daysOfTheYear_setPositions_end_"
)


def ns_date(ts: float) -> Any:
    """Returns `ts` epoch seconds as an NSDate."""
    return Foundation.NSDate.dateWithTimeIntervalSince1970_(ts)


def epoch(date: Any) -> float:
    """Returns `date` as epoch seconds."""
    return float(date.timeIntervalSince1970())


def due_ts(reminder: Any) -> float | None:
    """Returns the reminder's due time in epoch seconds, or None for an undated reminder."""
    components = reminder.dueDateComponents()
    if components is None:
        return None
    return epoch(Foundation.NSCalendar.currentCalendar().dateFromComponents_(components))


def _remind_ts(reminder: Any) -> float | None:
    for alarm in reminder.alarms() or []:
        date = alarm.absoluteDate()
        if date is not None:
            return epoch(date)
    return None


def due_components(due: str | None, due_date: str | None) -> Any | None:
    """Returns the due date components of `due` or `due_date`, or None when neither is given."""
    if due is not None and due_date is not None:
        raise ValueError("Give due or due_date, one of them.")
    if due is not None:
        return _components(datetime.fromisoformat(due), timed=True)
    if due_date is not None:
        return _components(datetime.fromisoformat(due_date), timed=False)
    return None


def event_record(event: Any) -> CalendarEvent:
    """Returns the calendar event as a `CalendarEvent`."""
    calendar = event.calendar()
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
        alarms_min=[
            round(-alarm.relativeOffset() / 60)
            for alarm in event.alarms() or []
            if alarm.relativeOffset() is not None
        ],
        status=_STATUSES.get(event.status(), "none"),
    )


def reminder_record(reminder: Any) -> ReminderItem:
    """Returns the reminder as a `ReminderItem`."""
    calendar = reminder.calendar()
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
        remind_ts=_remind_ts(reminder),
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
    days = [
        EventKit.EKRecurrenceDayOfWeek.dayOfWeek_(_WEEKDAYS[day])
        for day in recurrence.weekdays
    ]
    build = getattr(EventKit.EKRecurrenceRule.alloc(), _RECURRENCE_SELECTOR)
    return build(
        getattr(EventKit, _FREQUENCIES[recurrence.frequency]),
        recurrence.interval,
        days or None,
        None,
        None,
        None,
        None,
        None,
        end,
    )


def priority_name(value: int) -> str:
    """Returns the priority name of the EventKit value: 0 none, 1-4 high, 5 medium, 6-9 low."""
    if value == 0:
        return "none"
    if value <= 4:
        return "high"
    if value == 5:
        return "medium"
    return "low"


def _components(moment: datetime, timed: bool) -> Any:
    components = Foundation.NSDateComponents.alloc().init()
    components.setYear_(moment.year)
    components.setMonth_(moment.month)
    components.setDay_(moment.day)
    if timed:
        components.setHour_(moment.hour)
        components.setMinute_(moment.minute)
    return components


def _due_all_day(reminder: Any) -> bool:
    components = reminder.dueDateComponents()
    return (
        components is not None
        and components.hour() == Foundation.NSUndefinedDateComponent
    )


def _url(url: Any) -> str:
    return url.absoluteString() if url else ""


def _attendee(participant: Any) -> str:
    if participant.name():
        return str(participant.name())
    url = participant.URL()
    return _url(url).removeprefix("mailto:")
