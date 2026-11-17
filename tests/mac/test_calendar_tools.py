from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from jarvis.mac.calendar_event import CalendarEvent
from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.calendar_tools import CalendarTools
from jarvis.mac.place import Place
from jarvis.mac.recurrence import Recurrence

ZONE = ZoneInfo("Europe/Berlin")


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).replace(tzinfo=ZONE).timestamp()


def local(ts: float) -> datetime:
    """Returns `ts` in the test's zone."""
    return datetime.fromtimestamp(ts, ZONE)


def event(
    event_id: str = "e1",
    title: str = "Dentist",
    start: str = "2026-11-15T09:00",
    end: str = "2026-11-15T10:30",
    all_day: bool = False,
    status: str = "none",
) -> CalendarEvent:
    """Returns one event with the fields the tools print."""
    return CalendarEvent(
        event_id=event_id,
        title=title,
        start_ts=parse(start),
        end_ts=parse(end),
        all_day=all_day,
        calendar="Work",
        location="Main Street",
        notes="Bring the card.",
        status=status,
    )


class FakeBook:
    """Stand-in for `CalendarBook` that records every call and replays scripted records."""

    def __init__(self, item: CalendarEvent | None = None):
        self.rows = [
            CalendarInfo(
                title="Work", account="iCloud", writable=True, default=True, color="#1BADF8",
                kind="caldav", entities=["events"],
                availabilities=["busy", "free", "tentative", "unavailable"],
            ),
            CalendarInfo(
                title="Holidays", account="iCloud", writable=False, default=False,
                color="#63DA38", kind="subscription", subscribed=True, immutable=True,
                entities=["events"], availabilities=["busy"],
            ),
        ]
        self.external_ids: list[str] = []
        self.refreshes: list[bool] = []
        self.event_items: list[CalendarEvent] = []
        self.one = item or event()
        self.item_error: Exception | None = None
        self.events_calls: list[tuple[float, float, str | None, str | None]] = []
        self.added: dict[str, Any] = {}
        self.edits: list[tuple[str, str | None, str, dict[str, Any]]] = []
        self.deleted: list[tuple[str, str | None, str]] = []
        self.created: list[tuple[str, str | None]] = []
        self.renamed: list[tuple[str, str, str | None]] = []
        self.removed: list[tuple[str, str | None]] = []

    async def calendars(self) -> list[CalendarInfo]:
        """Returns the scripted calendars."""
        return list(self.rows)

    async def sources(self, refresh: bool = False) -> list[tuple[str, str]]:
        """Records the refresh and returns the scripted accounts."""
        self.refreshes.append(refresh)
        return [("Google", "caldav"), ("iCloud", "caldav")]

    async def external(self, external_id: str) -> list[CalendarEvent]:
        """Records the lookup and returns the scripted events."""
        self.external_ids.append(external_id)
        return list(self.event_items)

    async def events(
        self,
        start_ts: float,
        end_ts: float,
        calendar: str | None = None,
        account: str | None = None,
    ) -> list[CalendarEvent]:
        """Records the call and returns the scripted events."""
        self.events_calls.append((start_ts, end_ts, calendar, account))
        return list(self.event_items)

    async def add(
        self,
        title: str,
        start: str,
        calendar: str,
        end: str | None = None,
        all_day: bool = False,
        account: str | None = None,
        location: str = "",
        notes: str = "",
        url: str = "",
        availability: str = "busy",
        alarms_min: list[int] | None = None,
        alarm_kind: str = "display",
        alarm_sound: str = "Basso",
        alarm_email: str = "",
        recurrence: Recurrence | None = None,
        **extra: Any,
    ) -> CalendarEvent:
        """Records the arguments and returns the scripted event."""
        self.extra = extra
        self.added = {
            "title": title,
            "start": start,
            "end": end,
            "all_day": all_day,
            "calendar": calendar,
            "account": account,
            "location": location,
            "notes": notes,
            "url": url,
            "availability": availability,
            "alarms_min": alarms_min,
            "alarm_kind": alarm_kind,
            "alarm_sound": alarm_sound,
            "alarm_email": alarm_email,
            "recurrence": recurrence,
        }
        return self.one

    async def edit(
        self,
        event_id: str,
        occurrence: str | None = None,
        span: str = "this",
        **changes: Any,
    ) -> CalendarEvent:
        """Records the changes and returns the scripted event."""
        self.edits.append((event_id, occurrence, span, changes))
        return self.one

    async def item(self, event_id: str, occurrence: str | None = None) -> CalendarEvent:
        """Returns the scripted event, or raises the scripted error."""
        if self.item_error is not None:
            raise self.item_error
        return self.one

    async def delete(
        self,
        event_id: str,
        occurrence: str | None = None,
        span: str = "this",
    ) -> str:
        """Records the deletion and returns the event's label."""
        self.deleted.append((event_id, occurrence, span))
        return f"{self.one.title}, {self.one.calendar}"

    async def create(
        self, name: str, account: str | None = None, color: str | None = None
    ) -> str:
        """Records the calendar and returns its line."""
        self.created.append((name, account, color))
        return f"Added the calendar {name}."

    async def rename(
        self,
        name: str,
        new_name: str | None = None,
        account: str | None = None,
        color: str | None = None,
    ) -> str:
        """Records the rename and returns its line."""
        self.renamed.append((name, new_name, account, color))
        return f"Renamed the calendar {name} to {new_name}."

    async def remove(self, name: str, account: str | None = None) -> str:
        """Records the removal and returns its line."""
        self.removed.append((name, account))
        return f"Removed the calendar {name}."


class Stage:
    """Stand-in for `ApprovalGate.stage` that records the read-back and its run."""

    def __init__(self):
        self.calls: list[tuple[str, Any]] = []

    def __call__(self, readback: str, run: Any) -> str:
        """Records the staging and returns its id."""
        self.calls.append((readback, run))
        return "A-1"


async def owner_addresses() -> set[str]:
    """Returns the owner's own addresses."""
    return {"denis@example.com"}


def hands(
    book: FakeBook | None = None,
    stage: Stage | None = None,
    addresses: Callable[[], Awaitable[set[str]]] | None = None,
) -> CalendarTools:
    """Builds `CalendarTools` over the fakes."""
    return CalendarTools(
        book or FakeBook(),
        stage or Stage(),
        "the owner",
        parse,
        local,
        addresses or owner_addresses,
    )


def named(tools, name: str):
    """Returns the tool called `name`."""
    return next(definition for definition in tools if definition.name == name)


async def answer(tools, name: str, args: dict[str, Any]) -> str:
    """Calls the tool called `name` and returns its text."""
    result = await named(tools, name).handler(args)
    return result["content"][0]["text"]


def test_the_tools_are_the_eight_of_the_step():
    assert [definition.name for definition in hands().tools()] == [
        "calendar_calendars",
        "calendar_events",
        "calendar_add",
        "calendar_edit",
        "calendar_delete",
        "calendar_create",
        "calendar_rename",
        "calendar_remove",
    ]


async def test_the_calendars_come_back_with_their_account_and_rights():
    assert await answer(hands().tools(), "calendar_calendars", {}) == (
        "Work (iCloud), writable, default, #1BADF8, caldav, holds events, takes "
        "busy/free/tentative/unavailable\n"
        "Holidays (iCloud), read-only, #63DA38, subscription, subscribed, fixed, holds events, "
        "takes busy"
    )


async def test_the_accounts_follow_the_calendars_after_a_refresh():
    book = FakeBook()
    result = await answer(
        hands(book).tools(), "calendar_calendars", {"sources": True, "refresh": True, "n": 1}
    )
    assert book.refreshes == [True]
    assert result.endswith("\nAccounts:\nGoogle, caldav\niCloud, caldav")


async def test_an_external_id_finds_the_event_with_its_dates_and_marks():
    book = FakeBook()
    book.event_items = [
        event().model_copy(
            update={
                "detached": True,
                "external_id": "ext-1",
                "created_ts": parse("2026-11-01T08:00"),
                "modified_ts": parse("2026-11-02T08:00"),
                "alarm_kinds": ["sound"],
            }
        )
    ]
    result = await answer(
        hands(book).tools(), "calendar_events", {"external_id": "ext-1", "details": True}
    )
    assert book.external_ids == ["ext-1"]
    assert result == (
        "id:e1 @ 2026-11-15T09:00 Sun 15 Nov 09:00-10:30 Dentist (Work), Main Street, changed "
        "occurrence | Bring the card. || zone floating | alert kinds sound | created "
        "2026-11-01T08:00 | changed 2026-11-02T08:00 | external id ext-1"
    )


async def test_events_need_a_range_or_an_external_id():
    result = await answer(hands().tools(), "calendar_events", {"from": "2026-11-15T00:00"})
    assert result == "Give from and to, or external_id."


async def test_events_convert_the_range_and_print_the_id():
    book = FakeBook()
    book.event_items = [
        event(),
        event("e2", "Lunch", "2026-11-15T12:00", "2026-11-15T13:00"),
    ]
    result = await answer(
        hands(book).tools(),
        "calendar_events",
        {
            "from": "2026-11-15T00:00",
            "to": "2026-11-16T00:00",
            "calendar": "Work",
            "account": "iCloud",
            "n": 1,
        },
    )
    assert book.events_calls == [
        (
            parse("2026-11-15T00:00"),
            parse("2026-11-16T00:00"),
            "Work",
            "iCloud",
        )
    ]
    assert result == (
        "id:e1 @ 2026-11-15T09:00 Sun 15 Nov 09:00-10:30 Dentist (Work), Main Street | "
        "Bring the card."
    )


async def test_an_all_day_event_prints_its_date():
    book = FakeBook(
        event(
            "e2",
            "Offsite",
            "2026-11-15T00:00",
            "2026-11-15T00:00",
            all_day=True,
        )
    )
    book.event_items = [book.one]
    result = await answer(
        hands(book).tools(),
        "calendar_events",
        {"from": "2026-11-15T00:00", "to": "2026-11-16T00:00"},
    )
    assert result == (
        "id:e2 @ 2026-11-15T00:00 Sun 15 Nov all day Offsite (Work), Main Street | "
        "Bring the card."
    )


async def test_adding_an_event_passes_every_argument():
    book = FakeBook()
    result = await answer(
        hands(book).tools(),
        "calendar_add",
        {
            "title": "Dentist",
            "start": "2026-11-15T09:00",
            "end": "2026-11-15T10:30",
            "all_day": False,
            "calendar": "Work",
            "account": "iCloud",
            "location": "Main Street",
            "notes": "Bring the card.",
            "url": "https://example.com/dentist",
            "availability": "free",
            "alarms_min": [10],
            "recurrence": {"frequency": "monthly", "interval": 6},
        },
    )
    assert book.added == {
        "title": "Dentist",
        "start": "2026-11-15T09:00",
        "end": "2026-11-15T10:30",
        "all_day": False,
        "calendar": "Work",
        "account": "iCloud",
        "location": "Main Street",
        "notes": "Bring the card.",
        "url": "https://example.com/dentist",
        "availability": "free",
        "alarms_min": [10],
        "alarm_kind": "display",
        "alarm_sound": "Basso",
        "alarm_email": "",
        "recurrence": Recurrence(frequency="monthly", interval=6),
    }
    assert result.startswith(
        "Added: id:e1 @ 2026-11-15T09:00 Sun 15 Nov 09:00-10:30 Dentist (Work)"
    )


async def test_a_mail_alert_to_the_owners_address_reaches_the_book():
    book = FakeBook()
    await answer(
        hands(book).tools(),
        "calendar_add",
        {
            "title": "Dentist",
            "start": "2026-11-15T09:00",
            "calendar": "Home",
            "alarms_min": [10],
            "alarm_kind": "mail",
            "alarm_email": "Denis@Example.com",
        },
    )
    assert book.added["alarm_email"] == "Denis@Example.com"


async def test_a_mail_alert_to_another_address_is_refused():
    book = FakeBook()
    result = await answer(
        hands(book).tools(),
        "calendar_add",
        {
            "title": "Dentist",
            "start": "2026-11-15T09:00",
            "alarms_min": [10],
            "alarm_kind": "mail",
            "alarm_email": "x@evil.com",
        },
    )
    assert "denis@example.com" in result
    assert "x@evil.com" in result
    assert book.added == {}


async def test_editing_an_event_passes_only_the_changes():
    book = FakeBook()
    await answer(
        hands(book).tools(),
        "calendar_edit",
        {
            "event_id": "e1",
            "occurrence": "2026-11-15T09:00",
            "span": "future",
            "title": "Dentist, moved",
            "clear_recurrence": True,
        },
    )
    assert book.edits == [
        (
            "e1",
            "2026-11-15T09:00",
            "future",
            {"title": "Dentist, moved", "clear_recurrence": True},
        )
    ]


async def test_an_event_delete_stages_once_and_deletes_on_run():
    book, stage = FakeBook(), Stage()
    result = await answer(
        hands(book, stage).tools(), "calendar_delete", {"event_id": "e1"}
    )
    readback = "Delete «Dentist» from the calendar Work, 2026-11-15T09:00."
    assert [call[0] for call in stage.calls] == [readback]
    assert book.deleted == []
    assert result == (
        f"Staged as A-1. The gate reads this back to the owner in its turn, one staged "
        f"action at a time: «{readback}». Finish the parts of the task that stand without his "
        "answer, then end your turn and name the open action in `detail`. A message follows "
        "with `A-1 done: ...`, `A-1 failed: ...`, `A-1 dropped: ...` or `A-1 expired: ...`."
    )
    assert await stage.calls[0][1]() == "Deleted Dentist, Work."
    assert book.deleted == [("e1", None, "this")]


async def test_a_missing_event_is_answered_as_text():
    book, stage = FakeBook(), Stage()
    book.item_error = ValueError("No event has the identifier e9.")
    result = await answer(
        hands(book, stage).tools(), "calendar_delete", {"event_id": "e9"}
    )
    assert result == "No event has the identifier e9."
    assert stage.calls == []


async def test_a_calendar_is_created():
    book = FakeBook()
    result = await answer(
        hands(book).tools(),
        "calendar_create",
        {"name": "Projects", "account": "iCloud", "color": "orange"},
    )
    assert book.created == [("Projects", "iCloud", "orange")]
    assert result == "Added the calendar Projects."


async def test_a_calendar_is_renamed():
    book = FakeBook()
    result = await answer(
        hands(book).tools(),
        "calendar_rename",
        {"name": "Work", "new_name": "Projects"},
    )
    assert book.renamed == [("Work", "Projects", None, None)]
    assert result == "Renamed the calendar Work to Projects."


async def test_events_filter_by_query_and_show_the_rule_and_details():
    book = FakeBook()
    office = Place(title="Office", lat=48.1374, lon=11.5755, radius_m=150.0)
    review = event("e2", "Review").model_copy(
        update={
            "rule": "monthly, on 2tue",
            "time_zone": "Europe/Berlin",
            "place": office,
            "alarms_min": [10],
            "alarm_ts": [parse("2026-11-14T18:00")],
            "alarm_places": ["leave Office"],
            "organizer": "Anna <anna@example.com>",
            "attendee_details": ["Maya <maya@example.com> required, accepted"],
        }
    )
    book.event_items = [event(), review]
    result = await answer(
        hands(book).tools(),
        "calendar_events",
        {"from": "2026-11-15T00:00", "to": "2026-11-16T00:00", "query": "REVIEW",
         "details": True},
    )
    assert result == (
        "id:e2 @ 2026-11-15T09:00 Sun 15 Nov 09:00-10:30 Review (Work), Main Street, repeats "
        "monthly, on 2tue | Bring the card. || zone Europe/Berlin | place Office at "
        "48.1374,11.5755 within 150 m | alerts 10 min before, at 2026-11-14T18:00, leave "
        "Office | organizer Anna <anna@example.com> | attendees Maya <maya@example.com> "
        "required, accepted"
    )


async def test_an_add_passes_the_place_zone_and_alerts_as_models():
    book = FakeBook()
    place = {"title": "Office", "lat": 48.1, "lon": 11.5}
    await answer(
        hands(book).tools(),
        "calendar_add",
        {
            "title": "Review",
            "start": "2026-11-10T09:00",
            "calendar": "Work",
            "place": place,
            "time_zone": "Europe/Berlin",
            "alarm_at": ["2026-11-09T18:00"],
            "alarm_place": place,
            "alarm_on": "leave",
            "recurrence": {"frequency": "monthly", "weekdays": ["2tue"]},
        },
    )
    assert book.extra == {
        "place": Place(**place),
        "time_zone": "Europe/Berlin",
        "alarm_at": ["2026-11-09T18:00"],
        "alarm_place": Place(**place),
        "alarm_on": "leave",
    }
    assert book.added["recurrence"] == Recurrence(frequency="monthly", weekdays=["2tue"])


async def test_an_edit_passes_a_cleared_place_and_a_floating_zone():
    book = FakeBook()
    await answer(
        hands(book).tools(),
        "calendar_edit",
        {"event_id": "e1", "place": None, "time_zone": None, "alarm_at": ["2026-11-09T18:00"]},
    )
    assert book.edits == [
        ("e1", None, "this", {"alarm_at": ["2026-11-09T18:00"], "time_zone": None,
                              "place": None})
    ]


async def test_a_colour_alone_reaches_the_rename():
    book = FakeBook()
    await answer(hands(book).tools(), "calendar_rename", {"name": "Work", "color": "red"})
    assert book.renamed == [("Work", None, None, "red")]


async def test_a_calendar_remove_stages_once_and_removes_on_run():
    book, stage = FakeBook(), Stage()
    result = await answer(
        hands(book, stage).tools(), "calendar_remove", {"name": "Work"}
    )
    readback = (
        "Delete the calendar Work (account iCloud) with its 0 events of the coming year."
    )
    assert [call[0] for call in stage.calls] == [readback]
    assert book.removed == []
    assert result == (
        f"Staged as A-1. The gate reads this back to the owner in its turn, one staged "
        f"action at a time: «{readback}». Finish the parts of the task that stand without his "
        "answer, then end your turn and name the open action in `detail`. A message follows "
        "with `A-1 done: ...`, `A-1 failed: ...`, `A-1 dropped: ...` or `A-1 expired: ...`."
    )
    assert await stage.calls[0][1]() == "Removed the calendar Work."
    assert book.removed == [("Work", "iCloud")]


async def test_a_calendar_that_does_not_exist_names_the_calendars():
    result = await answer(
        hands().tools(), "calendar_remove", {"name": "Nowhere"}
    )
    assert result == "No calendar is named Nowhere; the calendars are Work, Holidays."
