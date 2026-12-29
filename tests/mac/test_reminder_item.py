from jarvis.mac.reminders.reminder_item import ReminderItem


def test_a_reminder_item_holds_the_eventkit_fields():
    item = ReminderItem(
        reminder_id="rem-1",
        title="Call the garage",
        due_ts=1_800_000_000.0,
        list_name="Reminders",
        notes="Before five",
    )
    assert item.reminder_id == "rem-1"
    assert item.due_ts == 1_800_000_000.0
    assert item.list_name == "Reminders"


def test_the_new_fields_default_to_an_open_plain_reminder():
    item = ReminderItem(
        reminder_id="rem-1",
        title="Call the garage",
        due_ts=None,
        list_name="Reminders",
        notes="",
    )
    assert item.priority == "none"
    assert item.all_day is False
    assert item.completed is False
    assert item.recurring is False
    assert item.url == ""
    assert item.alarm_ts == []
    assert item.start_ts is None


def test_a_reminder_item_holds_every_field():
    item = ReminderItem(
        reminder_id="rem-1",
        title="Call the garage",
        due_ts=1_800_000_000.0,
        list_name="Work",
        notes="Before five",
        priority="high",
        all_day=True,
        completed=True,
        recurring=True,
        url="https://example.com/garage",
    )
    assert item.priority == "high"
    assert item.all_day is True
    assert item.completed is True
    assert item.recurring is True
    assert item.url == "https://example.com/garage"
