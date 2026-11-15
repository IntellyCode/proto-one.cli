# ruff: noqa: N802

from datetime import datetime

import Foundation
import pytest

from jarvis.mac.event_store import REMINDER, EventStore
from jarvis.mac.eventkit_records import due_components
from jarvis.mac.recurrence import Recurrence
from jarvis.mac.reminder_book import ReminderBook

_UNITS = (
    Foundation.NSCalendarUnitYear
    | Foundation.NSCalendarUnitMonth
    | Foundation.NSCalendarUnitDay
    | Foundation.NSCalendarUnitHour
    | Foundation.NSCalendarUnitMinute
)


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).timestamp()


def components(ts: float):
    """Returns the calendar components of the epoch second `ts`, at minute resolution."""
    calendar = Foundation.NSCalendar.currentCalendar()
    date = Foundation.NSDate.dateWithTimeIntervalSince1970_(ts)
    return calendar.components_fromDate_(_UNITS, date)


class FakeDate:
    """A date whose epoch seconds the test scripts."""

    def __init__(self, ts: float):
        self._ts = ts

    def timeIntervalSince1970(self) -> float:
        """Returns the epoch seconds."""
        return self._ts


class FakeSource:
    """A reminder source whose title the test scripts."""

    def __init__(self, title: str):
        self._title = title

    def title(self) -> str:
        """Returns the source's title."""
        return self._title


class FakeCalendar:
    """A reminder list whose title, source and identifier the test scripts."""

    def __init__(self, title: str, account: str = "iCloud", identifier: str | None = None):
        self._title = title
        self._source = FakeSource(account)
        self._identifier = identifier or f"cal-{title}-{account}"

    def title(self) -> str:
        """Returns the list's title."""
        return self._title

    def setTitle_(self, title: str):
        """Sets the title."""
        self._title = title

    def source(self) -> FakeSource:
        """Returns the list's account."""
        return self._source

    def setSource_(self, source: FakeSource):
        """Sets the account."""
        self._source = source

    def calendarIdentifier(self) -> str:
        """Returns the list's identifier."""
        return self._identifier


class FakeAlarm:
    """An alarm holding its absolute time in epoch seconds."""

    def __init__(self, ts: float):
        self.ts = ts

    def absoluteDate(self) -> FakeDate:
        """Returns the alarm's absolute time."""
        return FakeDate(self.ts)


class FakeReminder:
    """A reminder holding the fields EventKit exposes to the book."""

    def __init__(
        self,
        reminder_id: str = "",
        title: str = "",
        due: float | None = None,
        due_date: str | None = None,
        list_name: str = "Reminders",
        notes: str = "",
        priority: int = 0,
        completed: bool = False,
        completion_ts: float | None = None,
    ):
        self._reminder_id = reminder_id
        self._title = title
        if due is not None:
            self._due_components = components(due)
        else:
            self._due_components = due_components(None, due_date)
        self._calendar = FakeCalendar(list_name)
        self._notes = notes
        self._priority = priority
        self._completed = completed
        self._completion_ts = completion_ts
        self._alarms: list[FakeAlarm] = []
        self._rules: list[object] = []
        self._url = None

    def calendarItemIdentifier(self) -> str:
        """Returns the reminder's identifier."""
        return self._reminder_id

    def title(self) -> str:
        """Returns the reminder's title."""
        return self._title

    def setTitle_(self, title: str):
        """Sets the title."""
        self._title = title

    def notes(self) -> str:
        """Returns the reminder's notes."""
        return self._notes

    def setNotes_(self, notes: str):
        """Sets the notes."""
        self._notes = notes

    def dueDateComponents(self):
        """Returns the due date components, or None for an undated reminder."""
        return self._due_components

    def setDueDateComponents_(self, components):
        """Sets the due date components."""
        self._due_components = components

    def calendar(self) -> FakeCalendar:
        """Returns the reminder's list."""
        return self._calendar

    def setCalendar_(self, calendar: FakeCalendar):
        """Sets the list."""
        self._calendar = calendar

    def isCompleted(self) -> bool:
        """Returns whether the reminder is done."""
        return self._completed

    def setCompleted_(self, done: bool):
        """Sets whether the reminder is done."""
        self._completed = done

    def completionDate(self) -> FakeDate | None:
        """Returns the completion time, or None for an open reminder."""
        return None if self._completion_ts is None else FakeDate(self._completion_ts)

    def alarms(self) -> list[FakeAlarm]:
        """Returns the reminder's alarms."""
        return list(self._alarms)

    def addAlarm_(self, alarm: FakeAlarm):
        """Adds an alarm."""
        self._alarms.append(alarm)

    def removeAlarm_(self, alarm: FakeAlarm):
        """Removes an alarm."""
        self._alarms.remove(alarm)

    def priority(self) -> int:
        """Returns the priority value."""
        return self._priority

    def setPriority_(self, priority: int):
        """Sets the priority value."""
        self._priority = priority

    def URL(self):
        """Returns the reminder's URL, or None."""
        return self._url

    def setURL_(self, url):
        """Sets the URL."""
        self._url = url

    def hasRecurrenceRules(self) -> bool:
        """Returns whether the reminder repeats."""
        return bool(self._rules)

    def setRecurrenceRules_(self, rules):
        """Sets the repeat rules."""
        self._rules = list(rules or [])

    def addRecurrenceRule_(self, rule):
        """Adds a repeat rule."""
        self._rules.append(rule)


class FakeEventKit:
    """The EventKit names the book uses to build reminders, alarms and lists."""

    class EKReminder:
        @staticmethod
        def reminderWithEventStore_(store) -> FakeReminder:
            """Returns a new fake reminder."""
            return FakeReminder(reminder_id="new-reminder")

    class EKAlarm:
        @staticmethod
        def alarmWithAbsoluteDate_(date) -> FakeAlarm:
            """Returns an alarm at `date`."""
            return FakeAlarm(date.timeIntervalSince1970())

    class EKCalendar:
        @staticmethod
        def calendarForEntityType_eventStore_(kind, store) -> FakeCalendar:
            """Returns a new fake list."""
            return FakeCalendar("")


class Access:
    """The access status of each entity kind, scripted by the test."""

    def __init__(self, reminders: int = 3):
        self.states = {REMINDER: reminders}

    def __call__(self, kind: int) -> int:
        """Returns the status of `kind`."""
        return self.states[kind]


class FakeStore:
    """An EventKit store held in Python lists, with each selector the book calls."""

    def __init__(
        self,
        access: Access,
        reminders: tuple[FakeReminder, ...] = (),
        lists: tuple[FakeCalendar, ...] = (),
        default: FakeCalendar | None = None,
        sources: tuple[FakeSource, ...] = (),
    ):
        self.access = access
        self.reminders = list(reminders)
        self.lists = list(lists)
        self._default = default or FakeCalendar("Reminders")
        self._sources = list(sources)
        self.saved_reminders: list[FakeReminder] = []
        self.removed_reminders: list[FakeReminder] = []
        self.saved_calendars: list[FakeCalendar] = []
        self.removed_calendars: list[FakeCalendar] = []
        self.predicates: list[object] = []
        self.deliver_reminders = True
        self.save_ok = True
        self.save_error = None

    def calendarsForEntityType_(self, kind) -> list[FakeCalendar]:
        """Returns the store's lists."""
        return list(self.lists)

    def defaultCalendarForNewReminders(self) -> FakeCalendar:
        """Returns the default list."""
        return self._default

    def sources(self) -> list[FakeSource]:
        """Returns the store's accounts."""
        return list(self._sources)

    def predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(
        self, start, end, calendars
    ):
        """Records the range and returns the incomplete-reminder marker."""
        self.predicates.append(("incomplete", calendars))
        return ("incomplete", calendars)

    def predicateForCompletedRemindersWithCompletionDateStarting_ending_calendars_(
        self, start, end, calendars
    ):
        """Records the range and returns the completed-reminder marker."""
        marker = (
            "completed",
            start.timeIntervalSince1970(),
            end.timeIntervalSince1970(),
            calendars,
        )
        self.predicates.append(marker)
        return marker

    def fetchRemindersMatchingPredicate_completion_(self, predicate, handler):
        """Passes the reminders of the predicate's range to `handler`."""
        if not self.deliver_reminders:
            return
        if predicate[0] == "completed":
            start, end = predicate[1], predicate[2]
            handler(
                [
                    reminder
                    for reminder in self.reminders
                    if reminder.completionDate() is not None
                    and start <= reminder.completionDate().timeIntervalSince1970() <= end
                ]
            )
            return
        handler(list(self.reminders))

    def calendarItemWithIdentifier_(self, identifier: str):
        """Returns the reminder with `identifier`, or None."""
        for reminder in [*self.reminders, *self.saved_reminders]:
            if reminder.calendarItemIdentifier() == identifier:
                return reminder
        return None

    def saveReminder_commit_error_(self, reminder, commit, error):
        """Records the saved reminder and reports the scripted result."""
        self.saved_reminders.append(reminder)
        return (self.save_ok, self.save_error)

    def removeReminder_commit_error_(self, reminder, commit, error):
        """Records the removed reminder and reports the scripted result."""
        self.removed_reminders.append(reminder)
        return (self.save_ok, self.save_error)

    def saveCalendar_commit_error_(self, calendar, commit, error):
        """Records the saved list and reports the scripted result."""
        self.saved_calendars.append(calendar)
        if self.save_ok:
            self.lists.append(calendar)
        return (self.save_ok, self.save_error)

    def removeCalendar_commit_error_(self, calendar, commit, error):
        """Records the removed list and reports the scripted result."""
        self.removed_calendars.append(calendar)
        if self.save_ok and calendar in self.lists:
            self.lists.remove(calendar)
        return (self.save_ok, self.save_error)


@pytest.fixture
def kit(monkeypatch):
    """Routes the book's object factories through the fakes."""
    monkeypatch.setattr("jarvis.mac.reminder_book.EventKit", FakeEventKit)


def build(store: FakeStore, timeout_s: float = 1.0) -> ReminderBook:
    """Returns a ReminderBook over the fake store."""
    return ReminderBook(EventStore(timeout_s, store=store, status=store.access), parse)


async def test_lists_name_each_list_with_its_account_and_default(kit):
    default = FakeCalendar("Reminders", "iCloud")
    store = FakeStore(
        Access(),
        lists=(default, FakeCalendar("Work", "Local")),
        default=default,
    )
    assert await build(store).lists() == [
        ("Reminders", "iCloud", True),
        ("Work", "Local", False),
    ]


async def test_open_orders_by_due_time_with_the_undated_last(kit):
    reminders = (
        FakeReminder("undated", "Someday"),
        FakeReminder("late", "Later", due=parse("2026-11-15T18:00")),
        FakeReminder("early", "Earlier", due=parse("2026-11-15T09:00")),
    )
    store = FakeStore(Access(), reminders=reminders)
    records = await build(store).open(None)
    assert [record.reminder_id for record in records] == ["early", "late", "undated"]


async def test_completed_reads_the_reminders_of_its_range(kit):
    reminders = (
        FakeReminder("late", "Later", completion_ts=parse("2026-11-15T18:00")),
        FakeReminder("early", "Earlier", completion_ts=parse("2026-11-15T09:00")),
        FakeReminder("open", "Open"),
    )
    store = FakeStore(Access(), reminders=reminders)
    records = await build(store).completed(
        parse("2026-11-15T00:00"), parse("2026-11-16T00:00")
    )
    assert [record.reminder_id for record in records] == ["early", "late"]


async def test_add_sets_the_due_alarm(kit):
    due = "2026-11-15T17:00"
    store = FakeStore(Access())
    record = await build(store).add("Call the garage", due=due, notes="Before five")
    saved = store.saved_reminders[0]
    assert saved.alarms()[0].ts == parse(due)
    assert record.due_ts == parse(due)
    assert record.list_name == "Reminders"
    assert record.notes == "Before five"


async def test_add_with_a_due_date_sets_a_day_without_an_alarm(kit):
    store = FakeStore(Access())
    record = await build(store).add("Call the garage", due_date="2026-11-15")
    saved = store.saved_reminders[0]
    assert saved.alarms() == []
    assert saved.dueDateComponents().hour() == Foundation.NSUndefinedDateComponent
    assert record.all_day is True
    assert record.due_ts == parse("2026-11-15T00:00")


async def test_add_with_remind_at_alerts_at_that_moment(kit):
    remind_at = "2026-11-14T20:00"
    store = FakeStore(Access())
    record = await build(store).add(
        "Call the garage", due_date="2026-11-15", remind_at=remind_at
    )
    saved = store.saved_reminders[0]
    assert [alarm.ts for alarm in saved.alarms()] == [parse(remind_at)]
    assert record.remind_ts == parse(remind_at)


async def test_add_sets_the_priority_the_url_and_the_rule(kit):
    store = FakeStore(Access())
    record = await build(store).add(
        "Call the garage",
        priority="high",
        url="https://example.com/garage",
        recurrence=Recurrence(frequency="daily", count=3),
    )
    saved = store.saved_reminders[0]
    assert saved.priority() == 1
    assert saved.URL().absoluteString() == "https://example.com/garage"
    assert saved.hasRecurrenceRules() is True
    assert record.priority == "high"
    assert record.url == "https://example.com/garage"
    assert record.recurring is True


async def test_edit_changes_the_fields(kit):
    reminder = FakeReminder("r-1", "Call the garage")
    store = FakeStore(Access(), reminders=(reminder,))
    record = await build(store).edit(
        "r-1",
        title="Call the mechanic",
        notes="Before five",
        priority="low",
        url="https://example.com/garage",
        completed=True,
    )
    assert reminder.title() == "Call the mechanic"
    assert reminder.notes() == "Before five"
    assert reminder.priority() == 9
    assert reminder.URL().absoluteString() == "https://example.com/garage"
    assert reminder.isCompleted() is True
    assert record.title == "Call the mechanic"


async def test_edit_sets_a_due_with_its_alarm(kit):
    reminder = FakeReminder("r-1", "Call the garage")
    store = FakeStore(Access(), reminders=(reminder,))
    due = "2026-11-15T17:00"
    record = await build(store).edit("r-1", due=due)
    assert reminder.alarms()[0].ts == parse(due)
    assert record.due_ts == parse(due)


async def test_complete_marks_the_reminder_done(kit):
    reminder = FakeReminder("r-1", "Call the garage")
    store = FakeStore(Access(), reminders=(reminder,))
    record = await build(store).complete("r-1")
    assert reminder.isCompleted() is True
    assert record.reminder_id == "r-1"
    assert store.saved_reminders == [reminder]


async def test_item_returns_the_reminder(kit):
    reminder = FakeReminder("r-1", "Call the garage", notes="Before five")
    store = FakeStore(Access(), reminders=(reminder,))
    record = await build(store).item("r-1")
    assert record.reminder_id == "r-1"
    assert record.notes == "Before five"


async def test_delete_removes_the_reminder_and_names_it(kit):
    reminder = FakeReminder("r-1", "Call the garage")
    store = FakeStore(Access(), reminders=(reminder,))
    assert await build(store).delete("r-1") == "Call the garage, list Reminders"
    assert store.removed_reminders == [reminder]


async def test_add_list_uses_the_account_source(kit):
    local = FakeSource("Local")
    store = FakeStore(Access(), sources=(FakeSource("iCloud"), local))
    line = await build(store).add_list("Work", account="Local")
    created = store.saved_calendars[0]
    assert created.title() == "Work"
    assert created.source() is local
    assert line == "Work, account Local"


async def test_rename_list_changes_the_title(kit):
    work = FakeCalendar("Work", "iCloud")
    store = FakeStore(Access(), lists=(work,))
    assert await build(store).rename_list("Work", "Job") == "Job, account iCloud"
    assert work.title() == "Job"
    assert store.saved_calendars == [work]


async def test_delete_list_removes_it(kit):
    work = FakeCalendar("Work", "iCloud")
    store = FakeStore(Access(), lists=(work,))
    assert await build(store).delete_list("Work") == "Work, account iCloud"
    assert store.removed_calendars == [work]
    assert store.lists == []
