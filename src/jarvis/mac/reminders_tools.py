from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.place import ALARM_ON, PLACE, Place
from jarvis.mac.recurrence import RECURRENCE, Recurrence
from jarvis.mac.reminder_book import ReminderBook
from jarvis.mac.reminder_flags import ReminderFlags
from jarvis.mac.reminder_item import ReminderItem
from jarvis.mac.tool_reply import ALREADY, STAGED, N, guarded
from jarvis.sdk.tool_reply import READ_ONLY, text

PRIORITY = {
    "type": "string",
    "enum": ["none", "low", "medium", "high"],
    "description": "How urgent it is: none, low, medium or high; none by default.",
}
DUE = {
    "type": "string",
    "description": "When it is due, an ISO local date-time, for example '2026-11-15T17:00'; "
    "the reminder alerts at that moment.",
}
DUE_DATE = {
    "type": "string",
    "description": "The day it is due, an ISO date, for example '2026-11-15'; a day without "
    "a time.",
}
REMIND_AT = {
    "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}],
    "description": "When the reminder alerts, one ISO local date-time or a list of them, for "
    "example '2026-11-15T08:30' or ['2026-11-14T18:00', '2026-11-15T08:30']; the due time "
    "when no alert is given.",
}
START = {
    "type": "string",
    "description": "When the owner can start on it, an ISO date such as '2026-11-13' or a "
    "date-time such as '2026-11-13T09:00'.",
}
LOCATION = {"type": "string", "description": "Where it happens, as text."}
TIME_ZONE = {
    "type": "string",
    "description": "The reminder's time zone, an IANA name such as 'Europe/Berlin'.",
}
ALARMS = {
    "type": "array",
    "items": {"type": "integer", "minimum": 0},
    "description": "The minutes before the due time of each alert, for example [60, 1440].",
}
COLOR = {
    "type": "string",
    "description": "The list's colour, a code such as '#1BADF8' or one of red, orange, "
    "yellow, green, blue, purple, brown, gray.",
}
LIST = {
    "type": "string",
    "description": "The reminder list's name; the default list when left out.",
}
MOVE_LIST = {
    "type": "string",
    "description": "The reminder list to move the reminder to.",
}
ACCOUNT = {
    "type": "string",
    "description": "The account the list belongs to, for when two lists share a name.",
}
NOTES = {"type": "string", "description": "What to keep about the reminder."}
URL = {
    "type": "string",
    "description": "A link to keep with it, for example 'https://example.com/lease'.",
}
REMINDER_ID = {
    "type": "string",
    "description": "The reminder's id, the one after `id:` that reminders_open wrote.",
}
REMINDERS_LISTS = (
    "reminders_lists",
    "Lists the Reminders lists, each with its account, whether it takes changes, the default "
    "mark, its colour and its type with the subscribed mark. Call it when the owner names a "
    "list and you need its exact name or account. `sources` lists the accounts with their "
    "types; `refresh` asks the accounts for their latest lists first. `n` caps the list at 20, "
    "at most 200.",
    {
        "type": "object",
        "properties": {
            "sources": {
                "type": "boolean",
                "description": "True lists the accounts, each with its type, after the lists.",
            },
            "refresh": {
                "type": "boolean",
                "description": "True refreshes the accounts before the listing.",
            },
            "n": N,
        },
    },
    READ_ONLY,
)

REMINDERS_OPEN = (
    "reminders_open",
    "Lists the open reminders, with their due times, between two moments or all of them, one "
    "per line with `id:<id>` first and the start, place, alerts and repeat rule where they are "
    "set. Call it when the owner asks what is due, or before marking, changing, flagging or "
    "deleting a reminder he names. `from` and `until` bound the due moment, ISO local "
    "date-times for example '2026-11-15T23:59', and every open reminder comes back when they "
    "are left out; `query` keeps the reminders whose title or notes hold the words; "
    "`include_completed` adds the completed ones, marked done; `flags` marks the flagged ones, "
    "a read through the Reminders app of about ten seconds, for when the owner asks about "
    "flags; `details` adds the completed, created and changed times, the people of a shared "
    "list's reminder and the external id; `list` and `account` narrow the list to one list; "
    "`n` caps the list at 20, at most 200.",
    {
        "type": "object",
        "properties": {
            "from": {
                "type": "string",
                "description": "The first due moment, an ISO local date-time, for example "
                "'2026-11-15T00:00'.",
            },
            "until": {
                "type": "string",
                "description": "The last due moment, an ISO local date-time, for example "
                "'2026-11-15T23:59'; every open reminder when left out.",
            },
            "query": {
                "type": "string",
                "description": "Words to find in the title or notes, for example 'garage'; "
                "the case of the letters is free.",
            },
            "include_completed": {
                "type": "boolean",
                "description": "True adds the completed reminders to the list.",
            },
            "flags": {
                "type": "boolean",
                "description": "True marks each flagged reminder, through the Reminders app.",
            },
            "details": {
                "type": "boolean",
                "description": "True adds the completed, created and changed times, the "
                "people and the external id to each line.",
            },
            "list": {"type": "string", "description": "The reminder list's name."},
            "account": ACCOUNT,
            "n": N,
        },
    },
    READ_ONLY,
)

REMINDERS_COMPLETED = (
    "reminders_completed",
    "Lists the reminders completed between two moments, one per line with `id:<id>` "
    "first. Call it when the owner asks what he has finished. `from` and `to` are ISO local "
    "date-times, for example '2026-11-01T00:00' and '2026-11-15T23:59'; `list` and `account` "
    "narrow the list to one list; `n` caps the list at 20, at most 200.",
    {
        "type": "object",
        "properties": {
            "from": {
                "type": "string",
                "description": "The first completion moment, an ISO local date-time, for "
                "example '2026-11-01T00:00'.",
            },
            "to": {
                "type": "string",
                "description": "The last completion moment, an ISO local date-time, for "
                "example '2026-11-15T23:59'.",
            },
            "list": {"type": "string", "description": "The reminder list's name."},
            "account": ACCOUNT,
            "n": N,
        },
        "required": ["from", "to"],
    },
    READ_ONLY,
)

REMINDER_ADD = (
    "reminder_add",
    "Adds a reminder to the Reminders app, which syncs to the owner's phone and Mac and alerts "
    "him there. `hold_intention` holds a thing you will say aloud yourself at a clock time "
    "while you run. `due` is an ISO local date-time, for example "
    "'2026-11-15T17:00', which alerts him at that moment; `due_date` is an ISO date, for "
    "example '2026-11-15', for a day without a time; give one of them. `remind_at` sets one "
    "or more alerts apart from the due time, for example a reminder due on Friday that alerts "
    "on Thursday evening; `alarms_min` alerts minutes before the due time; `alarm_place` with "
    "`alarm_on` alerts on arriving at or leaving a place. `start` is when he can start on it, "
    "`location` where it happens, `time_zone` its zone. `list` is the reminder list's name, "
    "the default list when left out; `account` picks the account when two lists share a name; "
    "`priority` is none, low, medium or high; `notes` and `url` keep what he needs; "
    "`recurrence` repeats it. Returns the reminder as stored with its id.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "What to be reminded of."},
            "due": DUE,
            "due_date": DUE_DATE,
            "remind_at": REMIND_AT,
            "alarms_min": ALARMS,
            "alarm_place": PLACE,
            "alarm_on": ALARM_ON,
            "start": START,
            "location": LOCATION,
            "time_zone": TIME_ZONE,
            "list": LIST,
            "account": ACCOUNT,
            "notes": NOTES,
            "priority": PRIORITY,
            "url": URL,
            "recurrence": RECURRENCE,
        },
        "required": ["title"],
    },
)

REMINDER_EDIT = (
    "reminder_edit",
    "Changes a reminder the owner names, by the id reminders_open wrote after `id:`. Give only "
    "the fields that change: `title`, `due` (an ISO local date-time, for example "
    "'2026-11-15T17:00'), `due_date` (an ISO date, for example '2026-11-15'), `clear_due` to "
    "take the date away, `clear_remind` to take every alert away, `start` or `clear_start`, "
    "`location`, `time_zone`, `notes`, `priority` none, low, medium or high, `url`, "
    "`completed`, `completed_at` (an ISO local date-time, which marks it done at that moment), "
    "`recurrence`, `clear_recurrence`, and `list` with `account` to move it. Any "
    "of `remind_at`, `alarms_min` and `alarm_place` with `alarm_on` sets the reminder's whole "
    "set of alerts to the ones given in the call. Returns the reminder as stored.",
    {
        "type": "object",
        "properties": {
            "reminder_id": REMINDER_ID,
            "title": {"type": "string", "description": "The reminder's new title."},
            "due": DUE,
            "due_date": DUE_DATE,
            "clear_due": {
                "type": "boolean",
                "description": "True takes the due date away from the reminder.",
            },
            "remind_at": REMIND_AT,
            "alarms_min": ALARMS,
            "alarm_place": PLACE,
            "alarm_on": ALARM_ON,
            "clear_remind": {
                "type": "boolean",
                "description": "True takes every alert away from the reminder.",
            },
            "start": START,
            "clear_start": {
                "type": "boolean",
                "description": "True takes the start date away from the reminder.",
            },
            "location": LOCATION,
            "time_zone": TIME_ZONE,
            "notes": NOTES,
            "priority": PRIORITY,
            "url": URL,
            "list": MOVE_LIST,
            "account": ACCOUNT,
            "completed": {
                "type": "boolean",
                "description": "True marks the reminder done; false opens it again.",
            },
            "completed_at": {
                "type": "string",
                "description": "When it was done, an ISO local date-time, for example "
                "'2026-11-14T18:30'.",
            },
            "recurrence": RECURRENCE,
            "clear_recurrence": {
                "type": "boolean",
                "description": "True takes the repeat rule away from the reminder.",
            },
        },
        "required": ["reminder_id"],
    },
)

REMINDER_DONE = (
    "reminder_done",
    "Marks a reminder done; its id comes from reminders_open, the id after `id:`. Call it when "
    "the owner says he finished the thing. Returns the reminder as stored.",
    {
        "type": "object",
        "properties": {"reminder_id": REMINDER_ID},
        "required": ["reminder_id"],
    },
)

REMINDER_FLAG = (
    "reminder_flag",
    "Flags or unflags a reminder in the Reminders app, the flag the owner sees beside it on his "
    "phone and Mac. `reminder_id` is the id reminders_open wrote after `id:`; `flagged` is true "
    "to set the flag and false to take it away. Returns the reminder's flag as Reminders holds "
    "it.",
    {
        "type": "object",
        "properties": {
            "reminder_id": REMINDER_ID,
            "flagged": {
                "type": "boolean",
                "description": "True sets the flag; false takes it away.",
            },
        },
        "required": ["reminder_id", "flagged"],
    },
)

REMINDER_DELETE = (
    "reminder_delete",
    "Deletes a reminder the owner asked to remove, after he says yes. `reminder_id` is the id "
    "reminders_open wrote after `id:`. The call returns an id and a read-back naming the "
    "reminder, its list and its due time; the gate reads it to the owner, and the deletion runs "
    "after his yes.",
    {
        "type": "object",
        "properties": {"reminder_id": REMINDER_ID},
        "required": ["reminder_id"],
    },
)

REMINDERS_LIST_ADD = (
    "reminders_list_add",
    "Adds a reminder list to the Reminders app. `name` is the list's name; `account` is the "
    "account it joins, the default account when left out; `color` is its colour. Returns the "
    "list with its account.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The new list's name."},
            "account": ACCOUNT,
            "color": COLOR,
        },
        "required": ["name"],
    },
)

REMINDERS_LIST_RENAME = (
    "reminders_list_rename",
    "Renames a reminder list or gives it a new colour. `name` is the list as it stands, "
    "`new_name` the name it takes, `color` its new colour, `account` the account when two lists "
    "share a name; give `new_name`, `color` or both. Returns the list with its name and "
    "account.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The list's name as it stands."},
            "new_name": {"type": "string", "description": "The name the list takes."},
            "color": COLOR,
            "account": ACCOUNT,
        },
        "required": ["name"],
    },
)

REMINDERS_LIST_DELETE = (
    "reminders_list_delete",
    "Deletes a reminder list with every reminder in it, after the owner says yes. `name` is the "
    "list, `account` the account when two lists share a name. The call returns an id and a "
    "read-back naming the list and its account; the gate reads it to the owner, and the deletion "
    "runs after his yes.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The list's name."},
            "account": ACCOUNT,
        },
        "required": ["name"],
    },
)

_EDIT_FIELDS = (
    "title",
    "due",
    "due_date",
    "clear_due",
    "alarms_min",
    "alarm_on",
    "clear_remind",
    "start",
    "clear_start",
    "location",
    "time_zone",
    "notes",
    "priority",
    "url",
    "account",
    "completed",
    "completed_at",
    "clear_recurrence",
)


class RemindersTools:
    """The Reminders tools of System 1 and of the workers.

    Reading tools return one reminder per line, `id:<id>` first. Acting tools call the
    book with the arguments they take. Staging tools resolve the reminder or the list, call
    `stage` once with a read-back naming it, and return the staging reply; the deletion runs
    when the owner says yes to the read-back.
    """

    def __init__(
        self,
        book: ReminderBook,
        flags: ReminderFlags,
        stage: Callable[[str, Callable[[], Awaitable[str]]], str],
        owner_label: str,
        parse: Callable[[str], float],
        local: Callable[[float], datetime],
    ):
        self._book = book
        self._flags = flags
        self._stage = stage
        self._owner = owner_label
        self._parse = parse
        self._local = local

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the reminders tools."""
        return [
            tool(*REMINDERS_LISTS)(guarded(self._lists)),
            tool(*REMINDERS_OPEN)(guarded(self._open)),
            tool(*REMINDERS_COMPLETED)(guarded(self._completed)),
            tool(*REMINDER_ADD)(guarded(self._add)),
            tool(*REMINDER_EDIT)(guarded(self._edit)),
            tool(*REMINDER_DONE)(guarded(self._done)),
            tool(*REMINDER_FLAG)(guarded(self._flag)),
            tool(*REMINDER_DELETE)(guarded(self._delete)),
            tool(*REMINDERS_LIST_ADD)(guarded(self._list_add)),
            tool(*REMINDERS_LIST_RENAME)(guarded(self._list_rename)),
            tool(*REMINDERS_LIST_DELETE)(guarded(self._list_delete)),
        ]

    async def _lists(self, args: dict[str, Any]) -> dict[str, Any]:
        sources = (
            await self._book.sources(args.get("refresh", False))
            if args.get("refresh") or args.get("sources")
            else []
        )
        rows = (await self._book.lists())[: _count(args)]
        lines = [_list_line(row) for row in rows] or ["No reminder lists."]
        if args.get("sources"):
            lines += ["Accounts:", *(f"{title}, {kind}" for title, kind in sources)]
        return text("\n".join(lines))

    async def _open(self, args: dict[str, Any]) -> dict[str, Any]:
        until = None if not args.get("until") else self._parse(args["until"])
        start = None if not args.get("from") else self._parse(args["from"])
        reminders = await self._book.open(
            until,
            args.get("list"),
            args.get("account"),
            from_ts=start,
            include_completed=args.get("include_completed", False),
        )
        if args.get("query"):
            words = args["query"].casefold()
            reminders = [
                reminder for reminder in reminders
                if words in f"{reminder.title} {reminder.notes}".casefold()
            ]
        if not reminders:
            return text("No open reminders.")
        flagged = await self._flags.flagged() if args.get("flags") else set()
        lines = [
            self._line(reminder, reminder.reminder_id in flagged)
            + (self._details(reminder) if args.get("details") else "")
            for reminder in reminders[: _count(args)]
        ]
        return text("\n".join(lines))

    async def _completed(self, args: dict[str, Any]) -> dict[str, Any]:
        reminders = await self._book.completed(
            self._parse(args["from"]),
            self._parse(args["to"]),
            args.get("list"),
            args.get("account"),
        )
        if not reminders:
            return text(
                f"No reminders were completed between {args['from']} and {args['to']}."
            )
        return text(
            "\n".join(self._line(reminder) for reminder in reminders[: _count(args)])
        )

    async def _add(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._book.add(
            args["title"],
            due=args.get("due"),
            due_date=args.get("due_date"),
            remind_at=_moments(args.get("remind_at")),
            list_name=args.get("list"),
            account=args.get("account"),
            notes=args.get("notes", ""),
            priority=args.get("priority", "none"),
            url=args.get("url", ""),
            recurrence=_recurrence(args.get("recurrence")),
            start=args.get("start"),
            location=args.get("location", ""),
            time_zone=args.get("time_zone"),
            alarms_min=args.get("alarms_min"),
            alarm_place=_place(args.get("alarm_place")),
            alarm_on=args.get("alarm_on", "arrive"),
        )
        return text(f"Added: {self._line(record)}. {ALREADY}")

    async def _edit(self, args: dict[str, Any]) -> dict[str, Any]:
        changes = {key: args[key] for key in _EDIT_FIELDS if key in args}
        if "list" in args:
            changes["list_name"] = args["list"]
        if "recurrence" in args:
            changes["recurrence"] = Recurrence(**args["recurrence"])
        if "remind_at" in args:
            changes["remind_at"] = _moments(args["remind_at"])
        if "alarm_place" in args:
            changes["alarm_place"] = _place(args["alarm_place"])
        record = await self._book.edit(args["reminder_id"], **changes)
        return text(f"Edited: {self._line(record)}. {ALREADY}")

    async def _done(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._book.complete(args["reminder_id"])
        return text(f"Done: {self._line(record)}. {ALREADY}")

    async def _flag(self, args: dict[str, Any]) -> dict[str, Any]:
        reminder = await self._book.item(args["reminder_id"])
        flagged = await self._flags.set(
            args["reminder_id"], reminder.list_name, reminder.title, args["flagged"]
        )
        words = "Flagged" if flagged else "Unflagged"
        return text(f"{words} «{reminder.title}».")

    async def _delete(self, args: dict[str, Any]) -> dict[str, Any]:
        reminder = await self._book.item(args["reminder_id"])
        readback = _delete_readback(reminder, self._local)

        async def run() -> str:
            return f"Deleted {await self._book.delete(reminder.reminder_id)}."

        action_id = self._stage(readback, run)
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))

    async def _list_add(self, args: dict[str, Any]) -> dict[str, Any]:
        label = await self._book.add_list(args["name"], args.get("account"), args.get("color"))
        return text(f"Added the list {label}.")

    async def _list_rename(self, args: dict[str, Any]) -> dict[str, Any]:
        label = await self._book.rename_list(
            args["name"], args.get("new_name"), args.get("account"), args.get("color")
        )
        return text(f"Changed the list to {label}.")

    async def _list_delete(self, args: dict[str, Any]) -> dict[str, Any]:
        rows = await self._book.lists()
        name, account = _one_list(rows, args["name"], args.get("account"))
        count = len(await self._book.open(None, name, account))
        readback = (
            f"Delete the reminder list {name} (account {account}) with its {count} open "
            "reminders."
        )

        async def run() -> str:
            return f"Deleted the list {await self._book.delete_list(name, account)}."

        action_id = self._stage(readback, run)
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))

    def _line(self, reminder: ReminderItem, flagged: bool = False) -> str:
        when = _when(reminder, self._local)
        due = "no due time" if when is None else f"due {when}"
        line = f"id:{reminder.reminder_id} {reminder.title}, {due}, list {reminder.list_name}"
        if reminder.start_ts is not None:
            line += f", starts {self._local(reminder.start_ts):%Y-%m-%dT%H:%M}"
        if reminder.location:
            line += f", at {reminder.location}"
        alerts = [
            f"{self._local(ts):%Y-%m-%dT%H:%M}" for ts in reminder.alarm_ts
            if ts != reminder.due_ts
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


def _count(args: dict[str, Any]) -> int:
    return args.get("n", 20)


def _recurrence(value: dict[str, Any] | None) -> Recurrence | None:
    return None if value is None else Recurrence(**value)


def _place(value: dict[str, Any] | None) -> Place | None:
    return None if value is None else Place(**value)


def _moments(value: str | list[str] | None) -> list[str] | None:
    return [value] if isinstance(value, str) else value


def _when(reminder: ReminderItem, local: Callable[[float], datetime]) -> str | None:
    if reminder.due_ts is None:
        return None
    moment = local(reminder.due_ts)
    if reminder.all_day:
        return f"{moment.date().isoformat()} all day"
    return moment.strftime("%Y-%m-%dT%H:%M")


def _delete_readback(
    reminder: ReminderItem, local: Callable[[float], datetime]
) -> str:
    when = _when(reminder, local)
    tail = "" if when is None else f", due {when}"
    return f"Delete «{reminder.title}» from the list {reminder.list_name}{tail}."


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
        raise ValueError(
            f"More than one reminder list is named {name}; name the account: {pairs}."
        )
    if not matches:
        titles = ", ".join(row.title for row in rows)
        raise ValueError(f"No reminder list is named {name}; the lists are {titles}.")
    return matches[0].title, matches[0].account
