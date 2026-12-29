from collections.abc import Callable
from typing import Any

import EventKit
import Foundation

from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.event_store import REMINDER, EventStore
from jarvis.mac.eventkit_records import (
    PRIORITIES,
    account_of,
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
from jarvis.mac.reminders.reminder_args import AddReminder, EditReminder, ReminderFields
from jarvis.mac.reminders.reminder_item import ReminderItem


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

    async def add(self, new: AddReminder) -> ReminderItem:
        """Saves the reminder and returns it as stored.

        It alerts at each `remind_at` moment, `alarms_min` minutes before the due time, and on
        arriving at or leaving `alarm_place`; with none of them it alerts at a timed `due`.
        """
        return await self._door.call(REMINDER, "add", self._add, new, write=True)

    async def edit(self, change: EditReminder) -> ReminderItem:
        """Changes the fields given of the reminder named and returns it as stored.

        Any of `remind_at`, `alarms_min` and `alarm_place` replaces the reminder's whole set of
        alerts; without them a new `due` or `due_date` moves the alerts to it.
        """
        return await self._door.call(REMINDER, "edit", self._edit, change, write=True)

    def _add(self, new: AddReminder) -> ReminderItem:
        reminder = EventKit.EKReminder.reminderWithEventStore_(self._door.store)
        reminder.setTitle_(new.title)
        reminder.setNotes_(new.notes)
        reminder.setCalendar_(self._calendar(new.list_name, new.account))
        if new.start is not None:
            reminder.setStartDateComponents_(date_components(new.start))
        components = due_components(new.due, new.due_date)
        if components is not None:
            reminder.setDueDateComponents_(components)
        if new.location:
            reminder.setLocation_(new.location)
        if new.time_zone is not None:
            reminder.setTimeZone_(ns_zone(new.time_zone))
        if new.remind_at or new.alarms_min or new.alarm_place is not None:
            alerts = self._alarms(new)
        else:
            alerts = self._due_alarms(new)
        for alarm in alerts:
            reminder.addAlarm_(alarm)
        reminder.setPriority_(PRIORITIES[new.priority])
        if new.url:
            reminder.setURL_(Foundation.NSURL.URLWithString_(new.url))
        if new.recurrence is not None:
            reminder.addRecurrenceRule_(rule(new.recurrence, self._parse))
        self._save(reminder)
        return reminder_record(reminder)

    def _edit(self, change: EditReminder) -> ReminderItem:
        reminder = self._reminder(change.reminder_id)
        with self._door.editing(reminder):
            given = change.model_fields_set
            if "time_zone" in given:
                reminder.setTimeZone_(ns_zone(change.time_zone))
            if "title" in given:
                reminder.setTitle_(change.title)
            if "notes" in given:
                reminder.setNotes_(change.notes)
            if "location" in given:
                reminder.setLocation_(change.location)
            if "list_name" in given:
                reminder.setCalendar_(self._calendar(change.list_name, change.account))
            standing_due = reminder.dueDateComponents()
            if change.clear_start:
                reminder.setStartDateComponents_(None)
            elif change.start is not None:
                reminder.setStartDateComponents_(date_components(change.start))
            new_due = change.due is not None or change.due_date is not None
            if change.clear_due:
                reminder.setDueDateComponents_(None)
            elif new_due:
                reminder.setDueDateComponents_(due_components(change.due, change.due_date))
            elif change.start is not None:
                reminder.setDueDateComponents_(standing_due)
            if change.clear_remind:
                _set_alarms(reminder, [])
            elif given & {"remind_at", "alarms_min", "alarm_place"}:
                _set_alarms(reminder, self._alarms(change))
            elif change.clear_due or new_due:
                _set_alarms(reminder, self._due_alarms(change))
            if "priority" in given:
                reminder.setPriority_(PRIORITIES[change.priority])
            if "url" in given:
                url = Foundation.NSURL.URLWithString_(change.url) if change.url else None
                reminder.setURL_(url)
            if "completed" in given:
                reminder.setCompleted_(change.completed)
            if change.completed_at is not None:
                reminder.setCompletionDate_(ns_date(self._parse(change.completed_at)))
            if change.clear_recurrence:
                reminder.setRecurrenceRules_(None)
            if change.recurrence is not None:
                reminder.setRecurrenceRules_([rule(change.recurrence, self._parse)])
            self._save(reminder)
        return reminder_record(reminder)

    async def complete(self, reminder_id: str) -> ReminderItem:
        """Marks the reminder done and returns it as stored."""

        def work() -> ReminderItem:
            reminder = self._door.store.calendarItemWithIdentifier_(reminder_id)
            if reminder is None:
                raise ValueError(f"No reminder has the identifier {reminder_id}.")
            reminder.setCompleted_(True)
            self._save(reminder)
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
            return f"{calendar.title()}, account {account_of(calendar)}"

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
            return f"{calendar.title()}, account {account_of(calendar)}"

        return await self._door.call(REMINDER, "rename_list", work, write=True)

    async def delete_list(self, name: str, account: str | None = None) -> str:
        """Removes a reminder list and returns it as `title, account A`."""

        def work() -> str:
            calendar = self._calendar(name, account)
            label = f"{calendar.title()}, account {account_of(calendar)}"
            ok, error = self._door.store.removeCalendar_commit_error_(calendar, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return label

        return await self._door.call(REMINDER, "delete_list", work, write=True)

    def _alarms(self, fields: ReminderFields) -> list[Any]:
        moments = fields.remind_at or []
        if isinstance(moments, str):
            moments = [moments]
        times = [self._parse(moment) for moment in moments]
        return build_alarms(fields.alarms_min, times, fields.alarm_place, fields.alarm_on)

    def _due_alarms(self, fields: ReminderFields) -> list[Any]:
        times = [self._parse(fields.due)] if fields.due else []
        return build_alarms([], times, None, fields.alarm_on)

    def _save(self, reminder: Any):
        ok, error = self._door.store.saveReminder_commit_error_(reminder, True, None)
        if not ok:
            raise RuntimeError(str(error))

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
            if calendar.title() == list_name
            and (account is None or account_of(calendar) == account)
        ]
        if len(matches) == 1:
            return matches[0]
        named = [calendar for calendar in calendars if calendar.title() == list_name]
        if len(named) > 1:
            pairs = ", ".join(f"{calendar.title()} ({account_of(calendar)})" for calendar in named)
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
