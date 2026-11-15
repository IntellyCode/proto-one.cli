from collections.abc import Callable
from typing import Any

import EventKit
import Foundation

from jarvis.mac.event_store import REMINDER, EventStore
from jarvis.mac.eventkit_records import (
    PRIORITIES,
    due_components,
    due_ts,
    epoch,
    ns_date,
    reminder_record,
    rule,
)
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

    async def lists(self) -> list[tuple[str, str, bool]]:
        """Returns every reminder list as `(title, account, is_default)`."""

        def work() -> list[tuple[str, str, bool]]:
            default = self._door.store.defaultCalendarForNewReminders()
            identifier = default.calendarIdentifier()
            return [
                (calendar.title(), _account(calendar), calendar.calendarIdentifier() == identifier)
                for calendar in self._door.store.calendarsForEntityType_(REMINDER)
            ]

        return await self._door.call(REMINDER, "lists", work)

    async def open(
        self,
        until_ts: float | None,
        list_name: str | None = None,
        account: str | None = None,
    ) -> list[ReminderItem]:
        """Returns the incomplete reminders due before `until_ts`, or every one for None."""

        def work() -> list[ReminderItem]:
            end = None if until_ts is None else ns_date(until_ts)
            predicate = (
                self._door.store
                .predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(
                    None, end, self._calendars(list_name, account)
                )
            )
            reminders = sorted(
                self._door.fetch_reminders(predicate),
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
            predicate = (
                self._door.store
                .predicateForCompletedRemindersWithCompletionDateStarting_ending_calendars_(
                    ns_date(start_ts), ns_date(end_ts), self._calendars(list_name, account)
                )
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
        remind_at: str | None = None,
        list_name: str | None = None,
        account: str | None = None,
        notes: str = "",
        priority: str = "none",
        url: str = "",
        recurrence: Recurrence | None = None,
    ) -> ReminderItem:
        """Saves one reminder and returns it as stored.

        The reminder alerts at `remind_at` when it is given, and at `due` when it is left out.
        """
        return await self._save(
            title, due, due_date, remind_at, list_name, account, notes, priority, url,
            recurrence,
        )

    async def edit(
        self,
        reminder_id: str,
        *,
        title: str | None = None,
        due: str | None = None,
        due_date: str | None = None,
        clear_due: bool = False,
        remind_at: str | None = None,
        clear_remind: bool = False,
        notes: str | None = None,
        priority: str | None = None,
        url: str | None = None,
        list_name: str | None = None,
        account: str | None = None,
        completed: bool | None = None,
        recurrence: Recurrence | None = None,
        clear_recurrence: bool = False,
    ) -> ReminderItem:
        """Changes the reminder's fields and returns it as stored.

        A new `due` moves the alert to it, and `remind_at` then sets the alert apart.
        """

        def work() -> ReminderItem:
            reminder = self._reminder(reminder_id)
            if title is not None:
                reminder.setTitle_(title)
            if notes is not None:
                reminder.setNotes_(notes)
            if list_name is not None:
                reminder.setCalendar_(self._calendar(list_name, account))
            if clear_due:
                reminder.setDueDateComponents_(None)
                _set_alarms(reminder, None)
            elif due is not None or due_date is not None:
                reminder.setDueDateComponents_(due_components(due, due_date))
                _set_alarms(reminder, self._parse(due) if due is not None else None)
            if clear_remind:
                _set_alarms(reminder, None)
            elif remind_at is not None:
                _set_alarms(reminder, self._parse(remind_at))
            if priority is not None:
                reminder.setPriority_(PRIORITIES[priority])
            if url is not None:
                reminder.setURL_(Foundation.NSURL.URLWithString_(url) if url else None)
            if completed is not None:
                reminder.setCompleted_(completed)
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

    async def add_list(self, name: str, account: str | None = None) -> str:
        """Creates a reminder list and returns it as `title, account A`."""

        def work() -> str:
            calendar = EventKit.EKCalendar.calendarForEntityType_eventStore_(
                REMINDER, self._door.store
            )
            calendar.setTitle_(name)
            calendar.setSource_(self._source(account))
            ok, error = self._door.store.saveCalendar_commit_error_(calendar, True, None)
            if not ok:
                raise RuntimeError(str(error))
            return f"{calendar.title()}, account {_account(calendar)}"

        return await self._door.call(REMINDER, "add_list", work, write=True)

    async def rename_list(
        self, name: str, new_name: str, account: str | None = None
    ) -> str:
        """Renames a reminder list and returns it as `title, account A`."""

        def work() -> str:
            calendar = self._calendar(name, account)
            calendar.setTitle_(new_name)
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

    async def _save(
        self,
        title: str,
        due: str | None,
        due_date: str | None,
        remind_at: str | None,
        list_name: str | None,
        account: str | None,
        notes: str,
        priority: str,
        url: str,
        recurrence: Recurrence | None,
    ) -> ReminderItem:
        def work() -> ReminderItem:
            reminder = EventKit.EKReminder.reminderWithEventStore_(self._door.store)
            reminder.setTitle_(title)
            reminder.setNotes_(notes)
            reminder.setCalendar_(self._calendar(list_name, account))
            components = due_components(due, due_date)
            if components is not None:
                reminder.setDueDateComponents_(components)
            alert = remind_at if remind_at is not None else due
            if alert is not None:
                reminder.addAlarm_(
                    EventKit.EKAlarm.alarmWithAbsoluteDate_(ns_date(self._parse(alert)))
                )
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


def _set_alarms(reminder: Any, ts: float | None):
    for alarm in list(reminder.alarms() or []):
        reminder.removeAlarm_(alarm)
    if ts is not None:
        reminder.addAlarm_(EventKit.EKAlarm.alarmWithAbsoluteDate_(ns_date(ts)))
