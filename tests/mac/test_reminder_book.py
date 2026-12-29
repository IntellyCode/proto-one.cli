"""What `ReminderBook` reads and writes in the store."""

from datetime import datetime

import Foundation
import pytest

from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.event_store import EventStore
from jarvis.mac.eventkit_records import color_hex, epoch, ns_color
from jarvis.mac.place import Place
from jarvis.mac.recurrence import Recurrence
from jarvis.mac.reminders.reminder_args import AddReminder, EditReminder
from jarvis.mac.reminders.reminder_book import ReminderBook
from tests.mac.eventkit_fake import FakeStore, Source, install, reminder, reminder_list


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).timestamp()


@pytest.fixture(autouse=True)
def fake_eventkit(monkeypatch):
    """Routes EventKit's factories through the fakes."""
    install(monkeypatch)


def build(store: FakeStore) -> ReminderBook:
    """Returns a ReminderBook over the fake store."""
    return ReminderBook(EventStore(1.0, store=store, status=lambda kind: 3), parse)


async def test_lists_name_each_list_with_its_account_and_default():
    default = reminder_list("Reminders", Color=ns_color("#FF0000"))
    store = FakeStore(
        lists=(default, reminder_list("Work", "Local", Color=ns_color("#FF0000"))),
        default=default,
    )
    shared = {"writable": True, "color": "#FF0000", "kind": "caldav", "entities": ["reminders"]}
    assert await build(store).lists() == [
        CalendarInfo(title="Reminders", account="iCloud", default=True, **shared),
        CalendarInfo(title="Work", account="Local", default=False, **shared),
    ]


async def test_completed_at_marks_the_reminder_done_at_that_moment():
    call = reminder("r-1", "Call the garage")
    store = FakeStore(reminders=(call,))
    record = await build(store).edit(
        EditReminder(reminder_id="r-1", completed_at="2026-11-14T18:30")
    )
    assert record.completed is True
    assert record.completed_ts == parse("2026-11-14T18:30")


async def test_open_orders_by_due_time_with_the_undated_last():
    reminders = (
        reminder("undated", "Someday"),
        reminder("late", "Later", due="2026-11-15T18:00"),
        reminder("early", "Earlier", due="2026-11-15T09:00"),
    )
    store = FakeStore(reminders=reminders)
    records = await build(store).open(None)
    assert [record.reminder_id for record in records] == ["early", "late", "undated"]


async def test_completed_reads_the_reminders_of_its_range():
    reminders = (
        reminder("late", "Later", completion="2026-11-15T18:00"),
        reminder("early", "Earlier", completion="2026-11-15T09:00"),
        reminder("open", "Open"),
    )
    store = FakeStore(reminders=reminders)
    records = await build(store).completed(parse("2026-11-15T00:00"), parse("2026-11-16T00:00"))
    assert [record.reminder_id for record in records] == ["early", "late"]


async def test_add_sets_the_due_alarm():
    due = "2026-11-15T17:00"
    store = FakeStore()
    record = await build(store).add(
        AddReminder(title="Call the garage", due=due, notes="Before five")
    )
    saved = store.saved_reminders[0]
    assert epoch(saved.alarms()[0].absoluteDate()) == parse(due)
    assert record.due_ts == parse(due)
    assert record.list_name == "Inbox"
    assert record.notes == "Before five"


async def test_add_with_a_due_date_sets_a_day_without_an_alarm():
    store = FakeStore()
    record = await build(store).add(AddReminder(title="Call the garage", due_date="2026-11-15"))
    saved = store.saved_reminders[0]
    assert saved.alarms() == []
    assert saved.dueDateComponents().hour() == Foundation.NSUndefinedDateComponent
    assert record.all_day is True
    assert record.due_ts == parse("2026-11-15T00:00")


async def test_add_with_remind_at_alerts_at_that_moment():
    remind_at = "2026-11-14T20:00"
    store = FakeStore()
    record = await build(store).add(
        AddReminder(title="Call the garage", due_date="2026-11-15", remind_at=[remind_at])
    )
    saved = store.saved_reminders[0]
    assert [epoch(alarm.absoluteDate()) for alarm in saved.alarms()] == [parse(remind_at)]
    assert record.alarm_ts == [parse(remind_at)]


async def test_add_sets_the_priority_the_url_and_the_rule():
    store = FakeStore()
    record = await build(store).add(
        AddReminder(
            title="Call the garage",
            priority="high",
            url="https://example.com/garage",
            recurrence=Recurrence(frequency="daily", count=3),
        )
    )
    saved = store.saved_reminders[0]
    assert saved.priority() == 1
    assert saved.URL().absoluteString() == "https://example.com/garage"
    assert saved.hasRecurrenceRules() is True
    assert record.priority == "high"
    assert record.url == "https://example.com/garage"
    assert record.recurring is True


async def test_edit_changes_the_fields():
    call = reminder("r-1", "Call the garage")
    store = FakeStore(reminders=(call,))
    record = await build(store).edit(
        EditReminder(
            reminder_id="r-1",
            title="Call the mechanic",
            notes="Before five",
            priority="low",
            url="https://example.com/garage",
            completed=True,
        )
    )
    assert call.title() == "Call the mechanic"
    assert call.notes() == "Before five"
    assert call.priority() == 9
    assert call.URL().absoluteString() == "https://example.com/garage"
    assert call.isCompleted() is True
    assert record.title == "Call the mechanic"


async def test_edit_sets_a_due_with_its_alarm():
    call = reminder("r-1", "Call the garage")
    store = FakeStore(reminders=(call,))
    due = "2026-11-15T17:00"
    record = await build(store).edit(EditReminder(reminder_id="r-1", due=due))
    assert epoch(call.alarms()[0].absoluteDate()) == parse(due)
    assert record.due_ts == parse(due)


async def test_add_sets_the_start_place_zone_and_several_alerts():
    store = FakeStore()
    office = Place(title="Office", lat=48.1374, lon=11.5755)
    record = await build(store).add(
        AddReminder(
            title="Bring the forms",
            due="2026-11-15T17:00",
            start="2026-11-13",
            location="Office",
            time_zone="Europe/Berlin",
            remind_at=["2026-11-14T18:00", "2026-11-15T08:00"],
            alarms_min=[60],
            alarm_place=office,
            alarm_on="leave",
        )
    )
    assert record.start_ts == parse("2026-11-13T00:00")
    assert record.location == "Office"
    assert record.time_zone == "Europe/Berlin"
    assert record.alarm_ts == [parse("2026-11-14T18:00"), parse("2026-11-15T08:00")]
    assert record.alarms_min == [60]
    assert record.alarm_places == ["leave Office"]


async def test_an_alert_in_an_edit_replaces_the_whole_set():
    call = reminder("r-1", "Call the garage", due="2026-11-15T17:00")
    store = FakeStore(reminders=(call,))
    book = build(store)
    await book.edit(EditReminder(reminder_id="r-1", remind_at=["2026-11-14T18:00"]))
    record = await book.edit(
        EditReminder(reminder_id="r-1", alarms_min=[30], start="2026-11-14T09:00")
    )
    assert record.alarm_ts == []
    assert record.alarms_min == [30]
    assert record.start_ts == parse("2026-11-14T09:00")
    cleared = await book.edit(EditReminder(reminder_id="r-1", clear_start=True, clear_remind=True))
    assert cleared.start_ts is None
    assert cleared.alarms_min == []


async def test_open_with_completed_reads_every_reminder_in_the_bounds():
    reminders = (
        reminder("done", "Filed", due="2026-11-15T09:00", Completed=True),
        reminder("open", "Open", due="2026-11-15T12:00"),
        reminder("later", "Later", due="2026-11-20T12:00"),
    )
    store = FakeStore(reminders=reminders)
    records = await build(store).open(
        parse("2026-11-16T00:00"), from_ts=parse("2026-11-15T00:00"), include_completed=True
    )
    assert [record.reminder_id for record in records] == ["done", "open"]
    assert records[0].completed is True
    assert store.predicates[-1] == ("all", None)


async def test_the_list_colour_is_set_on_add_and_rename():
    work = reminder_list("Work", "iCloud")
    store = FakeStore(lists=(work,), sources=(Source("iCloud"),))
    book = build(store)
    await book.add_list("Trips", account="iCloud", color="purple")
    assert color_hex(store.saved_calendars[0].color()) == "#CC73E1"
    assert await book.rename_list("Work", color="#1BADF8") == "Work, account iCloud"
    assert color_hex(work.color()) == "#1BADF8"


async def test_complete_marks_the_reminder_done():
    call = reminder("r-1", "Call the garage")
    store = FakeStore(reminders=(call,))
    record = await build(store).complete("r-1")
    assert call.isCompleted() is True
    assert record.reminder_id == "r-1"
    assert store.saved_reminders == [call]


async def test_item_returns_the_reminder():
    call = reminder("r-1", "Call the garage", Notes="Before five")
    store = FakeStore(reminders=(call,))
    record = await build(store).item("r-1")
    assert record.reminder_id == "r-1"
    assert record.notes == "Before five"


async def test_delete_removes_the_reminder_and_names_it():
    call = reminder("r-1", "Call the garage")
    store = FakeStore(reminders=(call,))
    assert await build(store).delete("r-1") == "Call the garage, list Reminders"
    assert store.removed_reminders == [call]


async def test_add_list_uses_the_account_source():
    local = Source("Local")
    store = FakeStore(sources=(Source("iCloud"), local))
    line = await build(store).add_list("Work", account="Local")
    created = store.saved_calendars[0]
    assert created.title() == "Work"
    assert created.source() is local
    assert line == "Work, account Local"


async def test_rename_list_changes_the_title():
    work = reminder_list("Work", "iCloud")
    store = FakeStore(lists=(work,))
    assert await build(store).rename_list("Work", "Job") == "Job, account iCloud"
    assert work.title() == "Job"
    assert store.saved_calendars == [work]


async def test_delete_list_removes_it():
    work = reminder_list("Work", "iCloud")
    store = FakeStore(lists=(work,))
    assert await build(store).delete_list("Work") == "Work, account iCloud"
    assert store.removed_calendars == [work]
    assert store.lists == []
