from collections.abc import Callable
from typing import Any

import EventKit
import Foundation

from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.event_store import REMINDER, EventStore
from jarvis.mac.eventkit_records import (
    PRIORITIES,
    build_alarms,
    calendar_info,
    date_components,
    due_components,
    due_ts,
    epoch,
    ns_color,
    ns_date,
    ns_zone,
    reminder_record,
    rule,
    source_rows,
)
from jarvis.mac.place import Place
from jarvis.mac.recurrence import Recurrence
from jarvis.mac.reminder_item import ReminderItem


class ReminderBook:
    """Every Reminders operation through EventKit.

    The book covers lists, open and completed reminders, adding, editing, completing, moving
    and deleting, and adding, renaming and deleting lists.
    """

    def __init__(self, door: EventStore, parse: Callable[[str], float]):
        self._door = door
        self._parse = parse

    async def lists(self) -> list[CalendarInfo]:
        """Returns every reminder list."""

        def work() -> list[CalendarInfo]:
            default = self._door.store.defaultCalendarForNewReminders()
            return [
                calendar_info(calendar, default)
                for calendar in self._door.store.calendarsForEntityType_(REMINDER)
            ]

        return await self._door.call(REMINDER, "lists", work)

    async def sources(self, refresh: bool = False) -> list[tuple[str, str]]:
        """Returns each account as `(title, type)`, after a refresh of them with `refresh`."""
        return await self._door.call(REMINDER, "sources", source_rows, self._door.store, refresh)

    async def open(
        self,
        until_ts: float | None,
        list_name: str | None = None,
        account: str | None = None,
        from_ts: float | None = None,
        include_completed: bool = False,
    ) -> list[ReminderItem]:
        """Returns the incomplete reminders due between `from_ts` and `until_ts`.

        A None bound leaves that side open. `include_completed` adds the completed reminders,
        and the bounds then keep the reminders whose due time falls between them.
        """

        def work() -> list[ReminderItem]:
            calendars = self._calendars(list_name, account)
            start = None if from_ts is None else ns_date(from_ts)
            end = None if until_ts is None else ns_date(until_ts)
            store = self._door.store
            if include_completed:
                predicate = store.predicateForRemindersInCalendars_(calendars)
            else:
                incomplete = (
                    store.predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_
                )
                predicate = incomplete(start, end, calendars)
            found = self._door.fetch_reminders(predicate)
            if include_completed and (from_ts is not None or until_ts is not None):
                found = [
                    reminder
                    for reminder in found
                    if _due_between(due_ts(reminder), from_ts, until_ts)
                ]
            reminders = sorted(
                found,
                key=lambda reminder: (
                    reminder.dueDateComponents() is None,
                    due_ts(reminder) or 0.0,
                ),
            )
            return [reminder_record(reminder) for reminder in reminders]

        return await self._door.call(REMINDER, "open", work)

    async def completed(
        self,
        start_ts: float,
        end_ts: float,
        list_name: str | None = None,
        account: str | None = None,
    ) -> list[ReminderItem]:
        """Returns the reminders completed between `start_ts` and `end_ts`."""

        def work() -> list[ReminderItem]:
            store = self._door.store
            completed = (
                store.predicateForCompletedRemindersWithCompletionDateStarting_ending_calendars_
            )
            predicate = completed(
                ns_date(start_ts), ns_date(end_ts), self._calendars(list_name, account)
            )
            reminders = sorted(
                self._door.fetch_reminders(predicate),
                key=lambda reminder: (
                    reminder.completionDate() is None,
                    _completed_ts(reminder) or 0.0,
                ),
            )
            return [reminder_record(reminder) for reminder in reminders]

        return await self._door.call(REMINDER, "completed", work)

    async def add(
        self,
        title: str,
        due: str | None = None,
        due_date: str | None = None,
        remind_at: list[str] | None = None,
        list_name: str | None = None,
        account: str | None = None,
        notes: str = "",
        priority: str = "none",
        url: str = "",
        recurrence: Recurrence | None = None,
        start: str | None = None,
        location: str = "",
        time_zone: str | None = None,
        alarms_min: list[int] | None = None,
        alarm_place: Place | None = None,
        alarm_on: str = "arrive",
    ) -> ReminderItem:
        """Saves one reminder and returns it as stored.

        The reminder alerts at each `remind_at` moment, `alarms_min` minutes before the due
        time, and on arriving at or leaving `alarm_place`; with none of them it alerts at a timed
        `due`. `start` is an ISO date or date-time, `time_zone` an IANA name.
        """

        def work() -> ReminderItem:
            reminder = EventKit.EKReminder.reminderWithEventStore_(self._door.store)
            reminder.setTitle_(title)
            reminder.setNotes_(notes)
            reminder.setCalendar_(self._calendar(list_name, account))
            if start is not None:
                reminder.setStartDateComponents_(date_components(start))
            components = due_components(due, due_date)
            if components is not None:
                reminder.setDueDateComponents_(components)
            if location:
                reminder.setLocation_(location)
            if time_zone is not None:
                reminder.setTimeZone_(ns_zone(time_zone))
            if remind_at or alarms_min or alarm_place is not None:
                alerts = self._alarms(remind_at or [], alarms_min or [], alarm_place, alarm_on)
            else:
                alerts = self._alarms([due] if due is not None else [], [], None, alarm_on)
            for alarm in alerts:
                reminder.addAlarm_(alarm)
            reminder.setPriority_(PRIORITIES[priority])
            if url:
                reminder.setURL_(Foundation.NSURL.URLWithString_(url))
            if recurrence is not None:
                reminder.addRecurrenceRule_(rule(recurrence, self._parse))
            ok, error = self._door.store.saveReminder_commit_error_(reminder, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return reminder_record(reminder)

        return await self._door.call(REMINDER, "add", work, write=True)

    async def edit(
        self,
        reminder_id: str,
        *,
        title: str | None = None,
        due: str | None = None,
        due_date: str | None = None,
        clear_due: bool = False,
        remind_at: list[str] | None = None,
        alarms_min: list[int] | None = None,
        alarm_place: Place | None = None,
        alarm_on: str = "arrive",
        clear_remind: bool = False,
        start: str | None = None,
        clear_start: bool = False,
        location: str | None = None,
        time_zone: str | None = None,
        notes: str | None = None,
        priority: str | None = None,
        url: str | None = None,
        list_name: str | None = None,
        account: str | None = None,
        completed: bool | None = None,
        completed_at: str | None = None,
        recurrence: Recurrence | None = None,
        clear_recurrence: bool = False,
    ) -> ReminderItem:
        """Changes the reminder's fields and returns it as stored.

        Any of `remind_at`, `alarms_min` and `alarm_place` sets the reminder's whole set of
        alerts to the ones given; without them a new timed `due` moves the alerts to it.
        `completed_at` marks the reminder done at that ISO moment.
        """

        def work() -> ReminderItem:
            reminder = self._reminder(reminder_id)
            if time_zone is not None:
                reminder.setTimeZone_(ns_zone(time_zone))
            if title is not None:
                reminder.setTitle_(title)
            if notes is not None:
                reminder.setNotes_(notes)
            if location is not None:
                reminder.setLocation_(location)
            if list_name is not None:
                reminder.setCalendar_(self._calendar(list_name, account))
            standing_due = reminder.dueDateComponents()
            if clear_start:
                reminder.setStartDateComponents_(None)
            elif start is not None:
                reminder.setStartDateComponents_(date_components(start))
            if clear_due:
                reminder.setDueDateComponents_(None)
            elif due is not None or due_date is not None:
                reminder.setDueDateComponents_(due_components(due, due_date))
            elif start is not None:
                reminder.setDueDateComponents_(standing_due)
            if clear_remind:
                _set_alarms(reminder, [])
            elif remind_at is not None or alarms_min is not None or alarm_place is not None:
                _set_alarms(
                    reminder,
                    self._alarms(remind_at or [], alarms_min or [], alarm_place, alarm_on),
                )
            elif clear_due or due is not None or due_date is not None:
                _set_alarms(reminder, self._alarms([due] if due else [], [], None, alarm_on))
            if priority is not None:
                reminder.setPriority_(PRIORITIES[priority])
            if url is not None:
                reminder.setURL_(Foundation.NSURL.URLWithString_(url) if url else None)
            if completed is not None:
                reminder.setCompleted_(completed)
            if completed_at is not None:
                reminder.setCompletionDate_(ns_date(self._parse(completed_at)))
            if clear_recurrence:
                reminder.setRecurrenceRules_(None)
            if recurrence is not None:
                reminder.setRecurrenceRules_([rule(recurrence, self._parse)])
            ok, error = self._door.store.saveReminder_commit_error_(reminder, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return reminder_record(reminder)

        return await self._door.call(REMINDER, "edit", work, write=True)

    async def complete(self, reminder_id: str) -> ReminderItem:
        """Marks the reminder done and returns it as stored."""

        def work() -> ReminderItem:
            reminder = self._door.store.calendarItemWithIdentifier_(reminder_id)
            if reminder is None:
                raise ValueError(f"No reminder has the identifier {reminder_id}.")
            reminder.setCompleted_(True)
            ok, error = self._door.store.saveReminder_commit_error_(reminder, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return reminder_record(reminder)

        return await self._door.call(REMINDER, "complete", work, write=True)

    async def item(self, reminder_id: str) -> ReminderItem:
        """Returns the reminder as the read-back of a staging tool shows it."""

        def work() -> ReminderItem:
            return reminder_record(self._reminder(reminder_id))

        return await self._door.call(REMINDER, "item", work)

    async def delete(self, reminder_id: str) -> str:
        """Removes the reminder and returns it as `title, list L`."""

        def work() -> str:
            reminder = self._reminder(reminder_id)
            label = f"{reminder.title()}, list {_list_name(reminder)}"
            ok, error = self._door.store.removeReminder_commit_error_(reminder, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return label

        return await self._door.call(REMINDER, "delete", work, write=True)

    async def add_list(
        self, name: str, account: str | None = None, color: str | None = None
    ) -> str:
        """Creates a reminder list and returns it as `title, account A`.

        `color` is a `#RRGGBB` code or a colour name.
        """

        def work() -> str:
            calendar = EventKit.EKCalendar.calendarForEntityType_eventStore_(
                REMINDER, self._door.store
            )
            calendar.setTitle_(name)
            calendar.setSource_(self._source(account))
            if color is not None:
                calendar.setColor_(ns_color(color))
            ok, error = self._door.store.saveCalendar_commit_error_(calendar, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return f"{calendar.title()}, account {_account(calendar)}"

        return await self._door.call(REMINDER, "add_list", work, write=True)

    async def rename_list(
        self,
        name: str,
        new_name: str | None = None,
        account: str | None = None,
        color: str | None = None,
    ) -> str:
        """Gives a reminder list its new name, colour or both; returns it as `title, account A`."""

        def work() -> str:
            if new_name is None and color is None:
                raise ValueError("Give new_name, color or both.")
            calendar = self._calendar(name, account)
            if new_name is not None:
                calendar.setTitle_(new_name)
            if color is not None:
                calendar.setColor_(ns_color(color))
            ok, error = self._door.store.saveCalendar_commit_error_(calendar, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return f"{calendar.title()}, account {_account(calendar)}"

        return await self._door.call(REMINDER, "rename_list", work, write=True)

    async def delete_list(self, name: str, account: str | None = None) -> str:
        """Removes a reminder list and returns it as `title, account A`."""

        def work() -> str:
            calendar = self._calendar(name, account)
            label = f"{calendar.title()}, account {_account(calendar)}"
            ok, error = self._door.store.removeCalendar_commit_error_(calendar, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return label

        return await self._door.call(REMINDER, "delete_list", work, write=True)

    def _alarms(
        self, moments: list[str], minutes: list[int], place: Place | None, on: str
    ) -> list[Any]:
        return build_alarms(minutes, [self._parse(moment) for moment in moments], place, on)

    def _reminder(self, reminder_id: str) -> Any:
        reminder = self._door.store.calendarItemWithIdentifier_(reminder_id)
        if reminder is None:
            raise ValueError(f"No reminder has the identifier {reminder_id}.")
        return reminder

    def _calendar(self, list_name: str | None, account: str | None = None) -> Any:
        if list_name is None:
            return self._door.store.defaultCalendarForNewReminders()
        calendars = self._door.store.calendarsForEntityType_(REMINDER)
        matches = [
            calendar
            for calendar in calendars
            if calendar.title() == list_name and (account is None or _account(calendar) == account)
        ]
        if len(matches) == 1:
            return matches[0]
        named = [calendar for calendar in calendars if calendar.title() == list_name]
        if len(named) > 1:
            pairs = ", ".join(f"{calendar.title()} ({_account(calendar)})" for calendar in named)
            raise ValueError(
                f"More than one reminder list is named {list_name}; name the account: {pairs}."
            )
        titles = ", ".join(calendar.title() for calendar in calendars)
        raise ValueError(f"No reminder list is named {list_name}; the lists are {titles}.")

    def _calendars(self, list_name: str | None, account: str | None) -> Any:
        return None if list_name is None else [self._calendar(list_name, account)]

    def _source(self, account: str | None) -> Any:
        if account is None:
            return self._door.store.defaultCalendarForNewReminders().source()
        sources = self._door.store.sources()
        for source in sources:
            if source.title() == account:
                return source
        titles = ", ".join(source.title() for source in sources)
        raise ValueError(f"No account is named {account}; the accounts are {titles}.")


def _account(calendar: Any) -> str:
    source = calendar.source()
    return source.title() if source else ""


def _list_name(reminder: Any) -> str:
    calendar = reminder.calendar()
    return calendar.title() if calendar else ""


def _completed_ts(reminder: Any) -> float | None:
    date = reminder.completionDate()
    return None if date is None else epoch(date)


def _set_alarms(reminder: Any, alarms: list[Any]):
    for alarm in list(reminder.alarms() or []):
        reminder.removeAlarm_(alarm)
    for alarm in alarms:
        reminder.addAlarm_(alarm)


def _due_between(ts: float | None, from_ts: float | None, until_ts: float | None) -> bool:
    if ts is None:
        return False
    return (from_ts is None or ts >= from_ts) and (until_ts is None or ts <= until_ts)
