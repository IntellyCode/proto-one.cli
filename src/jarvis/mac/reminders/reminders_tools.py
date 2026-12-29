"""The Reminders tools: list, write, flag and delete reminders and their lists."""

from collections.abc import Callable
from datetime import datetime

from loguru import logger
from pydantic import Field

from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.reminders.reminder_args import (
    Account,
    AddReminder,
    EditReminder,
    OneReminder,
)
from jarvis.mac.reminders.reminder_book import ReminderBook
from jarvis.mac.reminders.reminder_flags import ReminderFlags
from jarvis.mac.reminders.reminder_item import ReminderItem
from jarvis.mac.tool_reply import ALREADY, Count
from jarvis.tools import Act, Args, Tool

_COLOR = (
    "The list's colour, a code such as '#1BADF8' or one of red, orange, yellow, green, blue, "
    "purple, brown, gray."
)


class Lists(Args):
    """What `reminders_lists` lists."""

    sources: bool = Field(
        False, description="True lists the accounts, each with its type, after the lists."
    )
    refresh: bool = Field(False, description="True refreshes the accounts before the listing.")
    n: Count = 20


class Open(Args):
    """Which open reminders `reminders_open` returns."""

    from_: str = Field(
        "",
        alias="from",
        description="The first due moment, an ISO local date-time, for example '2026-11-15T00:00'.",
    )
    until: str = Field(
        "",
        description="The last due moment, an ISO local date-time, for example "
        "'2026-11-15T23:59'; every open reminder when left out.",
    )
    query: str = Field(
        "",
        description="Words to find in the title or notes, for example 'garage'; the case of the "
        "letters is free.",
    )
    include_completed: bool = Field(
        False, description="True adds the completed reminders to the list."
    )
    flags: bool = Field(
        False, description="True marks each flagged reminder, through the Reminders app."
    )
    details: bool = Field(
        False,
        description="True adds the completed, created and changed times, the people and the "
        "external id to each line.",
    )
    list_name: str = Field(None, alias="list", description="The reminder list's name.")
    account: Account = None
    n: Count = 20


class Completed(Args):
    """Which completed reminders `reminders_completed` returns."""

    from_: str = Field(
        alias="from",
        description="The first completion moment, an ISO local date-time, for example "
        "'2026-11-01T00:00'.",
    )
    to: str = Field(
        description="The last completion moment, an ISO local date-time, for example "
        "'2026-11-15T23:59'."
    )
    list_name: str = Field(None, alias="list", description="The reminder list's name.")
    account: Account = None
    n: Count = 20


class Flag(OneReminder):
    """A reminder's flag."""

    flagged: bool = Field(description="True sets the flag; false takes it away.")


class NewList(Args):
    """A reminder list to create."""

    name: str = Field(description="The new list's name.")
    account: Account = None
    color: str = Field(None, description=_COLOR)


class RenameList(Args):
    """A new name or colour for a list."""

    name: str = Field(description="The list's name as it stands.")
    new_name: str = Field(None, description="The name the list takes.")
    color: str = Field(None, description=_COLOR)
    account: Account = None


class OneList(Args):
    """A reminder list named."""

    name: str = Field(description="The list's name.")
    account: Account = None


class RemindersTools:
    """The Reminders tools.

    Reading tools return one reminder per line, `id:<id>` first. Each delete logs what it
    deletes.
    """

    def __init__(
        self,
        book: ReminderBook,
        flags: ReminderFlags,
        parse: Callable[[str], float],
        local: Callable[[float], datetime],
    ):
        self._book = book
        self._flags = flags
        self._parse = parse
        self._local = local

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the reminders tools."""
        return [
            Tool(
                "reminders_lists",
                "Lists the owner's Reminders lists.\n"
                "\n"
                "- Each line holds the list's name, account, whether it takes changes, the "
                "default mark, its colour and its type with the subscribed mark.\n"
                "- Use it for a list's exact name or account before an add or a move.\n"
                "- `sources` lists the accounts with their types; `refresh` asks the accounts for "
                "their latest lists first.\n"
                "- `n` caps the result: 20 by default, at most 200.",
                Lists,
                Act.LOOK,
                self._lists,
                agents=True,
                reads=True,
            ),
            Tool(
                "reminders_open",
                "Lists the open reminders with their due times.\n"
                "\n"
                "- One per line: `id:<id>` first, then the start, place, alerts and repeat rule "
                "where they are set.\n"
                "- `from` and `until` bound the due moment; every open reminder comes back when "
                "they are left out.\n"
                "- `query` keeps the reminders whose title or notes hold the words; `list` and "
                "`account` narrow the result to one list.\n"
                "- `include_completed` adds the completed ones, marked done.\n"
                "- `flags` marks the flagged ones through the Reminders app, a read of about ten "
                "seconds.\n"
                "- `details` adds the completed, created and changed times, the people of a "
                "shared list's reminder and the external id.\n"
                "- `n` caps the result: 20 by default, at most 200.",
                Open,
                Act.LOOK,
                self._open,
                reads=True,
            ),
            Tool(
                "reminders_completed",
                "Lists the reminders completed between two moments.\n"
                "\n"
                "- One per line with `id:<id>` first.\n"
                "- `list` and `account` narrow the result to one list.\n"
                "- `n` caps the result: 20 by default, at most 200.",
                Completed,
                Act.LOOK,
                self._completed,
                agents=True,
                reads=True,
            ),
            Tool(
                "reminder_add",
                "Adds a reminder to the Reminders app and returns the reminder as stored with its "
                "id.\n"
                "\n"
                "- The reminder syncs to the owner's phone and Mac and alerts him there.\n"
                "- `due` alerts at that moment; `due_date` is a day without a time; give one of "
                "them.\n"
                "- `remind_at` sets one or more alerts apart from the due time; `alarms_min` "
                "alerts minutes before the due time; `alarm_place` with `alarm_on` alerts on "
                "arriving at or leaving a place.\n"
                "- `list` is the default list when left out; `account` picks the account when two "
                "lists share a name.",
                AddReminder,
                Act.CHANGE,
                self._add,
            ),
            Tool(
                "reminder_edit",
                "Changes a reminder by its id and returns the reminder as stored.\n"
                "\n"
                "- `reminder_id` is the id `reminders_open` wrote after `id:`; only the fields "
                "given change.\n"
                "- `clear_due` takes the date away, `clear_remind` takes every alert away, "
                "`clear_start` takes the start away and `clear_recurrence` takes the repeat "
                "away.\n"
                "- `completed_at`, an ISO local date-time, marks the reminder done at that "
                "moment.\n"
                "- Any of `remind_at`, `alarms_min` and `alarm_place` with `alarm_on` sets the "
                "reminder's whole set of alerts to the ones given in the call.\n"
                "- `list` with `account` moves the reminder.",
                EditReminder,
                Act.CHANGE,
                self._edit,
            ),
            Tool(
                "reminder_done",
                "Marks a reminder done and returns the reminder as stored.\n"
                "\n"
                "- `reminder_id` is the id `reminders_open` wrote after `id:`.",
                OneReminder,
                Act.CHANGE,
                self._done,
            ),
            Tool(
                "reminder_flag",
                "Flags or unflags a reminder in the Reminders app and returns the reminder's flag "
                "as Reminders holds it.\n"
                "\n"
                "- The flag shows beside the reminder on the owner's phone and Mac.\n"
                "- `reminder_id` is the id `reminders_open` wrote after `id:`; `flagged` true "
                "sets the flag and false takes it away.",
                Flag,
                Act.CHANGE,
                self._flag,
            ),
            Tool(
                "reminder_delete",
                "Deletes a reminder and returns a line naming it.\n"
                "\n"
                "- `reminder_id` is the id `reminders_open` wrote after `id:`.",
                OneReminder,
                Act.JUDGED,
                self._delete,
            ),
            Tool(
                "reminders_list_add",
                "Adds a reminder list to the Reminders app and returns the list with its "
                "account.\n"
                "\n"
                "- `account` is the account it joins, the default account when left out.",
                NewList,
                Act.CHANGE,
                self._list_add,
            ),
            Tool(
                "reminders_list_rename",
                "Renames a reminder list or gives it a new colour and returns the list with its "
                "name and account.\n"
                "\n"
                "- Give `new_name`, `color` or both.\n"
                "- `account` tells two lists of one name apart.",
                RenameList,
                Act.CHANGE,
                self._list_rename,
            ),
            Tool(
                "reminders_list_delete",
                "Deletes a reminder list with every reminder in it and returns a line naming it.\n"
                "\n"
                "- `account` tells two lists of one name apart.",
                OneList,
                Act.JUDGED,
                self._list_delete,
            ),
        ]

    async def _lists(self, args: Lists) -> str:
        sources = await self._book.sources(args.refresh) if args.refresh or args.sources else []
        rows = (await self._book.lists())[: args.n]
        lines = [_list_line(row) for row in rows] or ["No reminder lists."]
        if args.sources:
            lines += ["Accounts:", *(f"{title}, {kind}" for title, kind in sources)]
        return "\n".join(lines)

    async def _open(self, args: Open) -> str:
        reminders = await self._book.open(
            self._parse(args.until) if args.until else None,
            args.list_name,
            args.account,
            from_ts=self._parse(args.from_) if args.from_ else None,
            include_completed=args.include_completed,
        )
        if args.query:
            words = args.query.casefold()
            reminders = [
                reminder
                for reminder in reminders
                if words in f"{reminder.title} {reminder.notes}".casefold()
            ]
        if not reminders:
            return "No open reminders."
        flagged = await self._flags.flagged() if args.flags else set()
        lines = [
            self._line(reminder, reminder.reminder_id in flagged)
            + (self._details(reminder) if args.details else "")
            for reminder in reminders[: args.n]
        ]
        return "\n".join(lines)

    async def _completed(self, args: Completed) -> str:
        reminders = await self._book.completed(
            self._parse(args.from_), self._parse(args.to), args.list_name, args.account
        )
        if not reminders:
            return f"No reminders were completed between {args.from_} and {args.to}."
        return "\n".join(self._line(reminder) for reminder in reminders[: args.n])

    async def _add(self, args: AddReminder) -> str:
        return f"Added: {self._line(await self._book.add(args))}. {ALREADY}"

    async def _edit(self, args: EditReminder) -> str:
        return f"Edited: {self._line(await self._book.edit(args))}. {ALREADY}"

    async def _done(self, args: OneReminder) -> str:
        record = await self._book.complete(args.reminder_id)
        return f"Done: {self._line(record)}. {ALREADY}"

    async def _flag(self, args: Flag) -> str:
        reminder = await self._book.item(args.reminder_id)
        flagged = await self._flags.set(
            args.reminder_id, reminder.list_name, reminder.title, args.flagged
        )
        words = "Flagged" if flagged else "Unflagged"
        return f"{words} «{reminder.title}»."

    async def _delete(self, args: OneReminder) -> str:
        reminder = await self._book.item(args.reminder_id)
        logger.info("Reminder delete: id={}", reminder.reminder_id)
        return f"Deleted {await self._book.delete(reminder.reminder_id)}."

    async def _list_add(self, args: NewList) -> str:
        label = await self._book.add_list(args.name, args.account, args.color)
        return f"Added the list {label}."

    async def _list_rename(self, args: RenameList) -> str:
        label = await self._book.rename_list(args.name, args.new_name, args.account, args.color)
        return f"Changed the list to {label}."

    async def _list_delete(self, args: OneList) -> str:
        rows = await self._book.lists()
        name, account = _one_list(rows, args.name, args.account)
        logger.info("Reminder list delete")
        return f"Deleted the list {await self._book.delete_list(name, account)}."

    def _line(self, reminder: ReminderItem, flagged: bool = False) -> str:
        when = _when(reminder, self._local)
        due = "no due time" if when is None else f"due {when}"
        line = f"id:{reminder.reminder_id} {reminder.title}, {due}, list {reminder.list_name}"
        if reminder.start_ts is not None:
            line += f", starts {self._local(reminder.start_ts):%Y-%m-%dT%H:%M}"
        if reminder.location:
            line += f", at {reminder.location}"
        alerts = [
            f"{self._local(ts):%Y-%m-%dT%H:%M}" for ts in reminder.alarm_ts if ts != reminder.due_ts
        ]
        alerts += [f"{minutes} min before due" for minutes in reminder.alarms_min]
        alerts += reminder.alarm_places
        if alerts:
            line += f", alerts {', '.join(alerts)}"
        if reminder.rule:
            line += f", repeats {reminder.rule}"
        if reminder.completed:
            line += ", done"
        if flagged:
            line += ", flagged"
        return line

    def _details(self, reminder: ReminderItem) -> str:
        parts = [
            f"{label} {self._local(ts):%Y-%m-%dT%H:%M}"
            for label, ts in (
                ("completed", reminder.completed_ts),
                ("created", reminder.created_ts),
                ("changed", reminder.modified_ts),
            )
            if ts is not None
        ]
        if reminder.attendees:
            parts.append(f"people {', '.join(reminder.attendees)}")
        if reminder.external_id:
            parts.append(f"external id {reminder.external_id}")
        return f" || {' | '.join(parts)}" if parts else ""


def _when(reminder: ReminderItem, local: Callable[[float], datetime]) -> str | None:
    if reminder.due_ts is None:
        return None
    moment = local(reminder.due_ts)
    if reminder.all_day:
        return f"{moment.date().isoformat()} all day"
    return moment.strftime("%Y-%m-%dT%H:%M")


def _list_line(row: CalendarInfo) -> str:
    mark = ", default" if row.default else ""
    rights = "writable" if row.writable else "read-only"
    subscribed = ", subscribed" if row.subscribed else ""
    return f"{row.title} ({row.account}), {rights}{mark}, {row.color}, {row.kind}{subscribed}"


def _one_list(rows: list[CalendarInfo], name: str, account: str | None) -> tuple[str, str]:
    matches = [
        row for row in rows if row.title == name and (account is None or row.account == account)
    ]
    if len(matches) > 1:
        pairs = ", ".join(f"{row.title} ({row.account})" for row in matches)
        raise ValueError(f"More than one reminder list is named {name}; name the account: {pairs}.")
    if not matches:
        titles = ", ".join(row.title for row in rows)
        raise ValueError(f"No reminder list is named {name}; the lists are {titles}.")
    return matches[0].title, matches[0].account
