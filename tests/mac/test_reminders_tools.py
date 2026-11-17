from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.place import Place
from jarvis.mac.recurrence import Recurrence
from jarvis.mac.reminder_item import ReminderItem
from jarvis.mac.reminders_tools import RemindersTools

ZONE = ZoneInfo("Europe/Berlin")


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).replace(tzinfo=ZONE).timestamp()


def local(ts: float) -> datetime:
    """Returns `ts` in the test's zone."""
    return datetime.fromtimestamp(ts, ZONE)


def reminder(
    reminder_id: str = "r1",
    title: str = "Call the garage",
    due: str | None = "2026-11-15T17:00",
    list_name: str = "Errands",
    all_day: bool = False,
    alarms: tuple[str, ...] = (),
) -> ReminderItem:
    """Returns one reminder with the fields the tools print."""
    return ReminderItem(
        reminder_id=reminder_id,
        title=title,
        due_ts=None if due is None else parse(due),
        list_name=list_name,
        notes="",
        all_day=all_day,
        alarm_ts=[parse(moment) for moment in alarms],
    )


def list_info(title: str, account: str, default: bool, color: str) -> CalendarInfo:
    """Returns one writable CalDAV reminder list."""
    return CalendarInfo(
        title=title, account=account, writable=True, default=default, color=color,
        kind="caldav", entities=["reminders"],
    )


class FakeBook:
    """Stand-in for `ReminderBook` that records every call and replays scripted records."""

    def __init__(self, item: ReminderItem | None = None):
        self.rows = [
            list_info("Errands", "iCloud", True, "#FF9500"),
            list_info("Work", "Google", False, "#1BADF8"),
        ]
        self.refreshes: list[bool] = []
        self.open_items: list[ReminderItem] = []
        self.completed_items: list[ReminderItem] = []
        self.one = item or reminder()
        self.item_error: Exception | None = None
        self.opened: list[tuple[float | None, str | None, str | None]] = []
        self.completed_calls: list[tuple[float, float, str | None, str | None]] = []
        self.added: dict[str, Any] = {}
        self.edits: list[tuple[str, dict[str, Any]]] = []
        self.completed_ids: list[str] = []
        self.deleted: list[str] = []
        self.added_lists: list[tuple[str, str | None]] = []
        self.renamed_lists: list[tuple[str, str, str | None]] = []
        self.deleted_lists: list[tuple[str, str | None]] = []

    async def lists(self) -> list[CalendarInfo]:
        """Returns the scripted lists."""
        return list(self.rows)

    async def sources(self, refresh: bool = False) -> list[tuple[str, str]]:
        """Records the refresh and returns the scripted accounts."""
        self.refreshes.append(refresh)
        return [("iCloud", "caldav")]

    async def open(
        self,
        until_ts: float | None,
        list_name: str | None = None,
        account: str | None = None,
        from_ts: float | None = None,
        include_completed: bool = False,
    ) -> list[ReminderItem]:
        """Records the call and returns the scripted open reminders."""
        self.opened.append((until_ts, list_name, account))
        self.open_bounds = (from_ts, include_completed)
        return list(self.open_items)

    async def completed(
        self,
        start_ts: float,
        end_ts: float,
        list_name: str | None = None,
        account: str | None = None,
    ) -> list[ReminderItem]:
        """Records the call and returns the scripted completed reminders."""
        self.completed_calls.append((start_ts, end_ts, list_name, account))
        return list(self.completed_items)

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
        **extra: Any,
    ) -> ReminderItem:
        """Records the arguments and returns the scripted reminder."""
        self.extra = extra
        self.added = {
            "title": title,
            "due": due,
            "due_date": due_date,
            "remind_at": remind_at,
            "list_name": list_name,
            "account": account,
            "notes": notes,
            "priority": priority,
            "url": url,
            "recurrence": recurrence,
        }
        return self.one

    async def edit(self, reminder_id: str, **changes: Any) -> ReminderItem:
        """Records the changes and returns the scripted reminder."""
        self.edits.append((reminder_id, changes))
        return self.one

    async def complete(self, reminder_id: str) -> ReminderItem:
        """Records the completion and returns the scripted reminder."""
        self.completed_ids.append(reminder_id)
        return self.one

    async def item(self, reminder_id: str) -> ReminderItem:
        """Returns the scripted reminder, or raises the scripted error."""
        if self.item_error is not None:
            raise self.item_error
        return self.one

    async def delete(self, reminder_id: str) -> str:
        """Records the deletion and returns the reminder's label."""
        self.deleted.append(reminder_id)
        return f"{self.one.title}, list {self.one.list_name}"

    async def add_list(
        self, name: str, account: str | None = None, color: str | None = None
    ) -> str:
        """Records the list and returns its label."""
        self.added_lists.append((name, account, color))
        return f"{name}, account {account or 'iCloud'}"

    async def rename_list(
        self,
        name: str,
        new_name: str | None = None,
        account: str | None = None,
        color: str | None = None,
    ) -> str:
        """Records the rename and returns the list's new label."""
        self.renamed_lists.append((name, new_name, account, color))
        return f"{new_name or name}, account {account or 'iCloud'}"

    async def delete_list(self, name: str, account: str | None = None) -> str:
        """Records the deletion and returns the list's label."""
        self.deleted_lists.append((name, account))
        return f"{name}, account {account}"


class FakeFlags:
    """Stand-in for `ReminderFlags` that records each flag and returns it."""

    def __init__(self, flagged: set[str] | None = None):
        self.calls: list[tuple[str, str, str, bool]] = []
        self.ids = flagged or set()

    async def flagged(self) -> set[str]:
        """Returns the scripted flagged ids."""
        return set(self.ids)

    async def set(
        self, reminder_id: str, list_name: str, title: str, flagged: bool
    ) -> bool:
        """Records the flag and returns it."""
        self.calls.append((reminder_id, list_name, title, flagged))
        return flagged


class Stage:
    """Stand-in for `ApprovalGate.stage` that records the read-back and its run."""

    def __init__(self):
        self.calls: list[tuple[str, Any]] = []

    def __call__(self, readback: str, run: Any) -> str:
        """Records the staging and returns its id."""
        self.calls.append((readback, run))
        return "A-1"


def hands(
    book: FakeBook | None = None,
    flags: FakeFlags | None = None,
    stage: Stage | None = None,
) -> RemindersTools:
    """Builds `RemindersTools` over the fakes."""
    return RemindersTools(
        book or FakeBook(),
        flags or FakeFlags(),
        stage or Stage(),
        "the owner",
        parse,
        local,
    )


def named(tools, name: str):
    """Returns the tool called `name`."""
    return next(definition for definition in tools if definition.name == name)


async def answer(tools, name: str, args: dict[str, Any]) -> str:
    """Calls the tool called `name` and returns its text."""
    result = await named(tools, name).handler(args)
    return result["content"][0]["text"]


def staged_line(action_id: str, readback: str) -> str:
    """Returns the staging line that carries `action_id` and `readback`."""
    return (
        f"Staged as {action_id}. The gate reads this back to the owner in its turn, one "
        f"staged action at a time: «{readback}». Finish the parts of the task that stand "
        f"without his answer, then end your turn and name the open action in `detail`. A "
        f"message follows with `{action_id} done: ...`, `{action_id} failed: ...`, "
        f"`{action_id} dropped: ...` or `{action_id} expired: ...`."
    )


async def test_the_lists_come_back_with_their_account_and_default():
    assert await answer(hands().tools(), "reminders_lists", {}) == (
        "Errands (iCloud), writable, default, #FF9500, caldav\n"
        "Work (Google), writable, #1BADF8, caldav"
    )


async def test_the_accounts_follow_the_lists():
    book = FakeBook()
    result = await answer(hands(book).tools(), "reminders_lists", {"sources": True})
    assert book.refreshes == [False]
    assert result.endswith("\nAccounts:\niCloud, caldav")


async def test_details_add_the_dates_people_and_external_id():
    book = FakeBook()
    book.open_items = [
        reminder().model_copy(
            update={
                "completed_ts": parse("2026-11-14T18:30"),
                "created_ts": parse("2026-11-01T08:00"),
                "attendees": ["Maya <maya@example.com>"],
                "external_id": "ext-r1",
            }
        )
    ]
    result = await answer(hands(book).tools(), "reminders_open", {"details": True})
    assert result == (
        "id:r1 Call the garage, due 2026-11-15T17:00, list Errands || completed "
        "2026-11-14T18:30 | created 2026-11-01T08:00 | people Maya <maya@example.com> | "
        "external id ext-r1"
    )


async def test_completed_at_reaches_the_book():
    book = FakeBook()
    await answer(
        hands(book).tools(),
        "reminder_edit",
        {"reminder_id": "r1", "completed_at": "2026-11-14T18:30"},
    )
    assert book.edits == [("r1", {"completed_at": "2026-11-14T18:30"})]


async def test_open_reminders_convert_the_moment_and_cap_the_count():
    book = FakeBook()
    book.open_items = [
        reminder("r1"),
        reminder("r2", "Call the bank", "2026-11-16T09:00"),
        reminder("r3", "Book the ferry", None),
    ]
    result = await answer(
        hands(book).tools(),
        "reminders_open",
        {"until": "2026-11-15T23:59", "n": 2},
    )
    assert book.opened == [(parse("2026-11-15T23:59"), None, None)]
    assert result == (
        "id:r1 Call the garage, due 2026-11-15T17:00, list Errands\n"
        "id:r2 Call the bank, due 2026-11-16T09:00, list Errands"
    )


async def test_completed_reminders_pass_the_range_and_the_list():
    book = FakeBook()
    book.completed_items = [reminder(due=None)]
    result = await answer(
        hands(book).tools(),
        "reminders_completed",
        {
            "from": "2026-11-01T00:00",
            "to": "2026-11-15T23:59",
            "list": "Errands",
            "account": "iCloud",
        },
    )
    assert book.completed_calls == [
        (
            parse("2026-11-01T00:00"),
            parse("2026-11-15T23:59"),
            "Errands",
            "iCloud",
        )
    ]
    assert result == "id:r1 Call the garage, no due time, list Errands"


async def test_adding_a_reminder_passes_every_argument():
    book = FakeBook()
    result = await answer(
        hands(book).tools(),
        "reminder_add",
        {
            "title": "Call the garage",
            "due": "2026-11-15T17:00",
            "list": "Errands",
            "account": "iCloud",
            "notes": "Ask for Anna",
            "priority": "high",
            "url": "https://example.com/garage",
            "recurrence": {"frequency": "weekly", "weekdays": ["mon", "thu"]},
        },
    )
    assert book.added == {
        "title": "Call the garage",
        "due": "2026-11-15T17:00",
        "due_date": None,
        "remind_at": None,
        "list_name": "Errands",
        "account": "iCloud",
        "notes": "Ask for Anna",
        "priority": "high",
        "url": "https://example.com/garage",
        "recurrence": Recurrence(frequency="weekly", weekdays=["mon", "thu"]),
    }
    assert result == (
        "Added: id:r1 Call the garage, due 2026-11-15T17:00, list Errands. "
        "You already said so; the reply ends here unless more was asked."
    )


async def test_editing_a_reminder_passes_only_the_changes():
    book = FakeBook()
    await answer(
        hands(book).tools(),
        "reminder_edit",
        {"reminder_id": "r1", "title": "Call the bank", "clear_due": True},
    )
    assert book.edits == [("r1", {"title": "Call the bank", "clear_due": True})]


async def test_a_reminder_is_marked_done():
    book = FakeBook()
    result = await answer(
        hands(book).tools(), "reminder_done", {"reminder_id": "r1"}
    )
    assert book.completed_ids == ["r1"]
    assert result == (
        "Done: id:r1 Call the garage, due 2026-11-15T17:00, list Errands. "
        "You already said so; the reply ends here unless more was asked."
    )


async def test_flagging_a_reminder_goes_through_the_reminders_scripting():
    flags = FakeFlags()
    result = await answer(
        hands(flags=flags).tools(),
        "reminder_flag",
        {"reminder_id": "r1", "flagged": False},
    )
    assert flags.calls == [("r1", "Errands", "Call the garage", False)]
    assert result == "Unflagged «Call the garage»."


async def test_a_reminder_delete_stages_once_and_deletes_on_run():
    book, stage = FakeBook(), Stage()
    result = await answer(
        hands(book, stage=stage).tools(), "reminder_delete", {"reminder_id": "r1"}
    )
    readback = "Delete «Call the garage» from the list Errands, due 2026-11-15T17:00."
    assert [call[0] for call in stage.calls] == [readback]
    assert book.deleted == []
    assert result == staged_line("A-1", readback)
    assert await stage.calls[0][1]() == "Deleted Call the garage, list Errands."
    assert book.deleted == ["r1"]


async def test_a_missing_reminder_is_answered_as_text():
    book, stage = FakeBook(), Stage()
    book.item_error = ValueError("No reminder has the identifier r9.")
    result = await answer(
        hands(book, stage=stage).tools(), "reminder_delete", {"reminder_id": "r9"}
    )
    assert result == "No reminder has the identifier r9."
    assert stage.calls == []


async def test_a_list_is_added():
    book = FakeBook()
    result = await answer(
        hands(book).tools(),
        "reminders_list_add",
        {"name": "Groceries", "account": "iCloud", "color": "green"},
    )
    assert book.added_lists == [("Groceries", "iCloud", "green")]
    assert result == "Added the list Groceries, account iCloud."


async def test_a_list_is_renamed():
    book = FakeBook()
    result = await answer(
        hands(book).tools(),
        "reminders_list_rename",
        {"name": "Errands", "new_name": "Groceries"},
    )
    assert book.renamed_lists == [("Errands", "Groceries", None, None)]
    assert result == "Changed the list to Groceries, account iCloud."


async def test_a_list_delete_stages_once_and_deletes_on_run():
    book, stage = FakeBook(), Stage()
    result = await answer(
        hands(book, stage=stage).tools(),
        "reminders_list_delete",
        {"name": "Errands"},
    )
    readback = (
        "Delete the reminder list Errands (account iCloud) with its 0 open reminders."
    )
    assert [call[0] for call in stage.calls] == [readback]
    assert book.deleted_lists == []
    assert result == staged_line("A-1", readback)
    assert await stage.calls[0][1]() == "Deleted the list Errands, account iCloud."
    assert book.deleted_lists == [("Errands", "iCloud")]


async def test_two_lists_with_one_name_ask_for_the_account():
    book, stage = FakeBook(), Stage()
    book.rows = [
        list_info("Errands", "iCloud", True, "#FF9500"),
        list_info("Errands", "Google", False, "#1BADF8"),
    ]
    result = await answer(
        hands(book, stage=stage).tools(),
        "reminders_list_delete",
        {"name": "Errands"},
    )
    assert result == (
        "More than one reminder list is named Errands; name the account: "
        "Errands (iCloud), Errands (Google)."
    )
    assert stage.calls == []


async def test_a_list_that_does_not_exist_names_the_lists():
    result = await answer(
        hands().tools(), "reminders_list_delete", {"name": "Nowhere"}
    )
    assert result == (
        "No reminder list is named Nowhere; the lists are Errands, Work."
    )


async def test_open_searches_bounds_and_marks_flags_and_completed():
    book = FakeBook()
    done = reminder("r2", "Call the garage again").model_copy(update={"completed": True})
    book.open_items = [
        reminder("r1", alarms=("2026-11-14T18:00", "2026-11-15T17:00")).model_copy(
            update={
                "start_ts": parse("2026-11-13T09:00"),
                "location": "Garage",
                "alarms_min": [60],
                "alarm_places": ["arrive Garage"],
                "rule": "monthly, on 2tue",
            }
        ),
        done,
        reminder("r3", "Book the ferry"),
    ]
    result = await answer(
        hands(book, FakeFlags({"r1"})).tools(),
        "reminders_open",
        {"from": "2026-11-01T00:00", "query": "GARAGE", "include_completed": True,
         "flags": True},
    )
    assert book.open_bounds == (parse("2026-11-01T00:00"), True)
    assert result == (
        "id:r1 Call the garage, due 2026-11-15T17:00, list Errands, starts 2026-11-13T09:00, "
        "at Garage, alerts 2026-11-14T18:00, 60 min before due, arrive Garage, repeats "
        "monthly, on 2tue, flagged\n"
        "id:r2 Call the garage again, due 2026-11-15T17:00, list Errands, done"
    )


async def test_open_reads_flags_only_when_asked():
    book, flags = FakeBook(), FakeFlags({"r1"})
    book.open_items = [reminder("r1")]
    flags.flagged = None
    result = await answer(hands(book, flags).tools(), "reminders_open", {})
    assert result == "id:r1 Call the garage, due 2026-11-15T17:00, list Errands"


async def test_an_add_passes_the_new_fields_and_one_moment_as_a_list():
    book = FakeBook()
    place = {"title": "Garage", "lat": 48.1, "lon": 11.5, "radius_m": 200}
    await answer(
        hands(book).tools(),
        "reminder_add",
        {
            "title": "Call the garage",
            "due": "2026-11-15T17:00",
            "remind_at": "2026-11-14T18:00",
            "alarms_min": [30],
            "alarm_place": place,
            "alarm_on": "leave",
            "start": "2026-11-13",
            "location": "Garage",
            "time_zone": "Europe/Berlin",
        },
    )
    assert book.added["remind_at"] == ["2026-11-14T18:00"]
    assert book.extra == {
        "start": "2026-11-13",
        "location": "Garage",
        "time_zone": "Europe/Berlin",
        "alarms_min": [30],
        "alarm_place": Place(**place),
        "alarm_on": "leave",
    }


async def test_an_edit_passes_the_alert_list_and_the_start():
    book = FakeBook()
    await answer(
        hands(book).tools(),
        "reminder_edit",
        {"reminder_id": "r1", "remind_at": ["2026-11-14T18:00", "2026-11-15T08:00"],
         "clear_start": True},
    )
    assert book.edits == [
        ("r1", {"clear_start": True, "remind_at": ["2026-11-14T18:00", "2026-11-15T08:00"]})
    ]
