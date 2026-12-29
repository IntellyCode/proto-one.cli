"""Every field of an event and a reminder, given, left out and emptied, down to the EventKit store.

`eventkit_fields.json` holds, for each case of `CASES`, what reached the store and the reply.
"""

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.config.automation_config import AutomationConfig
from jarvis.mac.mac import Mac
from jarvis.mac.mail.mail_mailboxes import MailMailboxes
from jarvis.tools import Toolset
from tests.mac.case_table import check, check_rows
from tests.mac.eventkit_fake import install
from tests.rig.permission import invoke

EXPECTED = Path(__file__).with_name("eventkit_fields.json")
PLACE = {"title": "Office", "lat": 48.5, "lon": 11.5}
NEAR = {**PLACE, "radius_m": 150}

EVENT = {"title": "Review", "start": "2026-11-20T09:00", "calendar": "Work"}
EVENT_FIELDS = {
    "end": ["2026-11-20T11:00"],
    "all_day": [True, False],
    "account": ["iCloud"],
    "location": ["Room 4", ""],
    "notes": ["Slides.", ""],
    "url": ["https://example.com/agenda", ""],
    "availability": ["free"],
    "alarms_min": [[10, 60], []],
    "alarm_kind": ["sound"],
    "alarm_sound": ["Glass"],
    "alarm_email": ["alex@example.com", ""],
    "alarm_at": [["2026-11-19T18:00"], []],
    "alarm_place": [PLACE],
    "alarm_on": ["leave"],
    "place": [NEAR],
    "time_zone": ["Europe/Berlin", None],
    "recurrence": [
        {"frequency": "daily"},
        {"frequency": "monthly", "interval": 2, "weekdays": ["2tue"], "count": 6},
        {"frequency": "yearly", "months": [3], "days_of_month": [-1], "until": "2027-12-31"},
    ],
}
EVENT_EDIT_FIELDS = {
    **EVENT_FIELDS,
    "title": ["Review, moved", ""],
    "start": ["2026-11-15T11:00"],
    "clear_recurrence": [True, False],
    "calendar": ["Home"],
    "place": [NEAR, None],
    "occurrence": ["2026-11-15T09:00"],
    "span": ["future", "this", "all"],
    "notes": ["Slides.", "", None],
}

REMINDER = {"title": "Pay rent"}
REMINDER_FIELDS = {
    "due": ["2026-11-20T17:00"],
    "due_date": ["2026-11-20"],
    "remind_at": ["2026-11-19T08:00", ["2026-11-18T08:00", "2026-11-19T08:00"], []],
    "alarms_min": [[60], []],
    "alarm_place": [PLACE],
    "alarm_on": ["leave"],
    "start": ["2026-11-19", "2026-11-19T09:00"],
    "location": ["Bank", ""],
    "time_zone": ["Europe/Berlin"],
    "list": ["Shop"],
    "account": ["Google"],
    "notes": ["Ask.", ""],
    "priority": ["high", "none"],
    "url": ["https://example.com/lease", ""],
    "recurrence": [{"frequency": "weekly", "weekdays": ["mon"]}],
}
REMINDER_EDIT_FIELDS = {
    **REMINDER_FIELDS,
    "title": ["Call Maya", ""],
    "clear_due": [True, False],
    "clear_remind": [True, False],
    "clear_start": [True, False],
    "completed": [True, False],
    "completed_at": ["2026-11-14T18:30"],
    "clear_recurrence": [True, False],
    "notes": ["Ask.", "", None],
}

PAIRS = {
    "calendar_add": [
        {"all_day": True, "end": "2026-11-22"},
        {"alarms_min": [5], "alarm_kind": "sound"},
        {"alarms_min": [5], "alarm_kind": "sound", "alarm_sound": "Glass"},
        {"alarms_min": [5], "alarm_kind": "mail", "alarm_email": "Alex@Example.com"},
        {"alarms_min": [5], "alarm_kind": "mail", "alarm_email": "x@evil.com"},
        {"alarms_min": [5], "alarm_kind": "mail"},
        {"alarm_place": PLACE, "alarm_on": "leave"},
        {"recurrence": {"frequency": "daily", "count": 2, "until": "2027-01-01"}},
        {"time_zone": "Mars/Olympus"},
        {"calendar": "Nowhere"},
        {"place": {"title": "Office"}},
        {"recurrence": {"frequency": "weekly", "weekdays": ["monday"]}},
    ],
    "calendar_edit": [
        {"alarms_min": [5], "alarm_kind": "sound"},
        {"alarm_at": ["2026-11-15T08:00"], "alarm_on": "leave"},
        {"alarms_min": [5], "alarm_kind": "mail", "alarm_email": "alex@example.com"},
        {"alarms_min": [5], "alarm_kind": "mail", "alarm_email": "x@evil.com"},
        {"clear_recurrence": True, "recurrence": {"frequency": "daily"}},
        {"recurrence": {"frequency": "daily", "interval": 0}},
        {"calendar": "Home", "account": "Google"},
        {"start": "2026-11-16T09:00", "end": "2026-11-16T10:00", "all_day": True},
    ],
    "reminder_add": [
        {"due": "2026-11-20T17:00", "due_date": "2026-11-20"},
        {"due": "2026-11-20T17:00", "alarms_min": [60]},
        {"due": "2026-11-20T17:00", "remind_at": []},
        {"alarm_place": PLACE, "alarm_on": "leave"},
        {"list": "Shop", "account": "Google"},
        {"list": "Nowhere"},
    ],
    "reminder_edit": [
        {"clear_due": True, "due": "2026-11-20T17:00"},
        {"clear_start": True, "start": "2026-11-19"},
        {"start": "2026-11-13", "due_date": "2026-11-20"},
        {"clear_remind": True, "alarms_min": [5]},
        {"due": "2026-11-20T17:00", "alarms_min": [5]},
        {"clear_recurrence": True, "recurrence": {"frequency": "daily"}},
        {"list": "Shop", "account": "Google"},
    ],
}


def cases() -> dict[str, tuple[str, dict]]:
    """Each case as `name -> (tool, arguments)`."""
    found = {}
    for tool, base, fields in (
        ("calendar_add", EVENT, EVENT_FIELDS),
        ("calendar_edit", {"event_id": "e1"}, EVENT_EDIT_FIELDS),
        ("reminder_add", REMINDER, REMINDER_FIELDS),
        ("reminder_edit", {"reminder_id": "r1"}, REMINDER_EDIT_FIELDS),
    ):
        found[f"{tool} nothing more"] = (tool, base)
        for field, values in fields.items():
            for value in values:
                found[f"{tool} {field}={value!r}"] = (tool, {**base, field: value})
        for extra in PAIRS[tool]:
            found[f"{tool} {extra!r}"] = (tool, {**base, **extra})
    for tool, args in (
        ("calendar_delete", {"event_id": "e1"}),
        ("calendar_delete", {"event_id": "e1", "span": "future"}),
        ("calendar_delete", {"event_id": "e1", "occurrence": "2026-11-15T09:00"}),
        ("calendar_delete", {"event_id": "e9"}),
        ("calendar_create", {"name": "Trips"}),
        ("calendar_create", {"name": "Trips", "account": "Google", "color": "red"}),
        ("calendar_rename", {"name": "Work", "new_name": "Job"}),
        ("calendar_rename", {"name": "Work", "color": "#1BADF8", "account": "iCloud"}),
        ("calendar_rename", {"name": "Work"}),
        ("calendar_remove", {"name": "Home"}),
        ("reminder_done", {"reminder_id": "r1"}),
        ("reminder_delete", {"reminder_id": "r1"}),
        ("reminders_list_add", {"name": "Trips"}),
        ("reminders_list_add", {"name": "Trips", "account": "Google", "color": "red"}),
        ("reminders_list_rename", {"name": "Shop", "new_name": "Buy"}),
        ("reminders_list_rename", {"name": "Shop", "color": "blue", "account": "Google"}),
        ("reminders_list_delete", {"name": "Shop"}),
        ("reminders_list_delete", {"name": "Nowhere"}),
    ):
        found[f"{tool} {args!r}"] = (tool, args)
    return found


CASES = cases()


async def reached(monkeypatch, tool: str, args: dict) -> list[str]:
    """Calls `tool` as the server serves it and returns what reached the store, then the reply.

    A refusal by the arguments' schema reads `refused`, whatever its words.
    """
    store = install(monkeypatch)

    async def addresses(self) -> set[str]:
        return {"alex@example.com"}

    monkeypatch.setattr(MailMailboxes, "addresses", addresses)
    values = dict.fromkeys(AutomationConfig.model_fields, False)
    mac = Mac(
        AutomationConfig(**{**values, "calendar": True, "mail": True}),
        "the owner",
        lambda text: datetime.fromisoformat(text).timestamp(),
        datetime.fromtimestamp,
        queue_name="Jarvis queue",
        queue_file=Path("music_queue.json"),
        readable=lambda path: None,
        writable=lambda path: None,
        chrome_env={},
        typer=object(),
        clipboard=object(),
    )
    server = Toolset(mac.tools(), None).server("jarvis")
    reply, failed = await invoke(SimpleNamespace(mcp_servers={"jarvis": server}), tool, args)
    if failed and (reply.startswith("Input validation error") or reply.startswith("`")):
        reply = "refused"
    return [*store.log, f"{'error' if failed else 'reply'}: {reply}"]


@pytest.mark.parametrize("case", CASES)
async def test_what_reaches_the_store(monkeypatch, case):
    check(EXPECTED, CASES, case, await reached(monkeypatch, *CASES[case]))


def test_the_table_holds_the_cases():
    check_rows(EXPECTED, CASES)
