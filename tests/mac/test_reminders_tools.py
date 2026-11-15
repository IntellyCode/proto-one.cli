from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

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
    remind_ts: str | None = None,
) -> ReminderItem:
    """Returns one reminder with the fields the tools print."""
    return ReminderItem(
        reminder_id=reminder_id,
        title=title,
        due_ts=None if due is None else parse(due),
        list_name=list_name,
        notes="",
        all_day=all_day,
        remind_ts=None if remind_ts is None else parse(remind_ts),
    )


class FakeBook:
    """Stand-in for `ReminderBook` that records every call and replays scripted records."""

    def __init__(self, item: ReminderItem | None = None):
        self.rows = [("Errands", "iCloud", True), ("Work", "Google", False)]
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

    async def lists(self) -> list[tuple[str, str, bool]]:
        """Returns the scripted lists."""
        return list(self.rows)

    async def open(
        self,
        until_ts: float | None,
        list_name: str | None = None,
        account: str | None = None,
    ) -> list[ReminderItem]:
        """Records the call and returns the scripted open reminders."""
        self.opened.append((until_ts, list_name, account))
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
    ) -> ReminderItem:
        """Records the arguments and returns the scripted reminder."""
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

    async def add_list(self, name: str, account: str | None = None) -> str:
        """Records the list and returns its label."""
        self.added_lists.append((name, account))
        return f"{name}, account {account or 'iCloud'}"

    async def rename_list(
        self, name: str, new_name: str, account: str | None = None
    ) -> str:
        """Records the rename and returns the list's new label."""
        self.renamed_lists.append((name, new_name, account))
        return f"{new_name}, account {account or 'iCloud'}"

    async def delete_list(self, name: str, account: str | None = None) -> str:
        """Records the deletion and returns the list's label."""
        self.deleted_lists.append((name, account))
        return f"{name}, account {account}"


class FakeFlags:
    """Stand-in for `ReminderFlags` that records each flag and returns it."""

    def __init__(self):
        self.calls: list[tuple[str, str, str, bool]] = []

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
        "Errands (iCloud), default\nWork (Google)"
    )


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
        {"name": "Groceries", "account": "iCloud"},
    )
    assert book.added_lists == [("Groceries", "iCloud")]
    assert result == "Added the list Groceries, account iCloud."


async def test_a_list_is_renamed():
    book = FakeBook()
    result = await answer(
        hands(book).tools(),
        "reminders_list_rename",
        {"name": "Errands", "new_name": "Groceries"},
    )
    assert book.renamed_lists == [("Errands", "Groceries", None)]
    assert result == "Renamed the list to Groceries, account iCloud."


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
    book.rows = [("Errands", "iCloud", True), ("Errands", "Google", False)]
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
