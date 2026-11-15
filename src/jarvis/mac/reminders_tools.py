from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.mac.recurrence import Recurrence
from jarvis.mac.reminder_book import ReminderBook
from jarvis.mac.reminder_flags import ReminderFlags
from jarvis.mac.reminder_item import ReminderItem
from jarvis.mac.tool_reply import guarded, text

READ_ONLY = ToolAnnotations(readOnlyHint=True)
_ALREADY = "You already said so; the reply ends here unless more was asked."
_STAGED = (
    "Staged as {id}. The gate reads this back to {owner} in its turn, one staged action at a "
    "time: «{readback}». Finish the parts of the task that stand without his answer, then end "
    "your turn and name the open action in `detail`. A message follows with `{id} done: ...`, "
    "`{id} failed: ...`, `{id} dropped: ...` or `{id} expired: ...`."
)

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
    "type": "string",
    "description": "When the reminder alerts, an ISO local date-time, for example "
    "'2026-11-15T08:30'; the due time when left out.",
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
N = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 20,
    "description": "How many to list, at most 200; 20 by default.",
}
REMINDER_ID = {
    "type": "string",
    "description": "The reminder's id, the one after `id:` that reminders_open wrote.",
}
RECURRENCE = {
    "type": "object",
    "description": "The repeat rule that carries the reminder into the future.",
    "properties": {
        "frequency": {
            "type": "string",
            "enum": ["daily", "weekly", "monthly", "yearly"],
            "description": "How often it repeats.",
        },
        "interval": {
            "type": "integer",
            "minimum": 1,
            "description": "How many units apart the repeats are; 1 by default.",
        },
        "weekdays": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
            },
            "description": "The days of a weekly rule, for example ['mon', 'thu'].",
        },
        "count": {
            "type": "integer",
            "minimum": 1,
            "description": "How many times it repeats in all.",
        },
        "until": {
            "type": "string",
            "description": "The last day it repeats, an ISO date, for example '2026-12-31'.",
        },
    },
    "required": ["frequency"],
}

REMINDERS_LISTS = (
    "reminders_lists",
    "Lists the Reminders lists, each with its account and the default mark. Call it when the "
    "owner names a list and you need its exact name or account. `n` caps the list at 20, at "
    "most 200.",
    {"type": "object", "properties": {"n": N}},
    READ_ONLY,
)

REMINDERS_OPEN = (
    "reminders_open",
    "Lists the open reminders, with their due times, up to a moment or all of them, one per "
    "line with `id:<id>` first. Call it when the owner asks what is due, or before "
    "marking, changing, flagging or deleting a reminder he names. `until` is the last due "
    "moment, an ISO local date-time for example '2026-11-15T23:59', and every open reminder "
    "comes back when it is left out; `list` and `account` narrow the list to one list; `n` "
    "caps the list at 20, at most 200.",
    {
        "type": "object",
        "properties": {
            "until": {
                "type": "string",
                "description": "The last due moment, an ISO local date-time, for example "
                "'2026-11-15T23:59'; every open reminder when left out.",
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
    "example '2026-11-15', for a day without a time; give one of them. `remind_at` sets the "
    "alert apart from the due time, for example a reminder due on Friday that alerts on "
    "Thursday evening. `list` is the reminder list's name, the default list when left out; "
    "`account` picks the account when two lists share a name; `priority` is none, low, medium "
    "or high; `notes` and `url` keep what he needs; `recurrence` repeats it. Returns the "
    "reminder as stored with its id.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "What to be reminded of."},
            "due": DUE,
            "due_date": DUE_DATE,
            "remind_at": REMIND_AT,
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
    "take the date away, `remind_at` to set when it alerts apart from the due time, "
    "`clear_remind` to take the alert away, `notes`, `priority` none, low, medium or high, "
    "`url`, `completed`, `recurrence`, `clear_recurrence`, and `list` with `account` to move "
    "it. Returns the reminder as stored.",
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
            "clear_remind": {
                "type": "boolean",
                "description": "True takes the alert away from the reminder.",
            },
            "notes": NOTES,
            "priority": PRIORITY,
            "url": URL,
            "list": MOVE_LIST,
            "account": ACCOUNT,
            "completed": {
                "type": "boolean",
                "description": "True marks the reminder done; false opens it again.",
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
    "account it joins, the default account when left out. Returns the list with its account.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The new list's name."},
            "account": ACCOUNT,
        },
        "required": ["name"],
    },
)

REMINDERS_LIST_RENAME = (
    "reminders_list_rename",
    "Renames a reminder list. `name` is the list as it stands, `new_name` the name it takes, "
    "`account` the account when two lists share a name. Returns the list with its new name and "
    "account.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The list's name as it stands."},
            "new_name": {"type": "string", "description": "The name the list takes."},
            "account": ACCOUNT,
        },
        "required": ["name", "new_name"],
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
    "remind_at",
    "clear_remind",
    "notes",
    "priority",
    "url",
    "account",
    "completed",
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
        rows = (await self._book.lists())[: _count(args)]
        if not rows:
            return text("No reminder lists.")
        return text("\n".join(_list_line(row) for row in rows))

    async def _open(self, args: dict[str, Any]) -> dict[str, Any]:
        until = None if not args.get("until") else self._parse(args["until"])
        reminders = await self._book.open(
            until, args.get("list"), args.get("account")
        )
        if not reminders:
            return text("No open reminders.")
        return text(
            "\n".join(self._line(reminder) for reminder in reminders[: _count(args)])
        )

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
            remind_at=args.get("remind_at"),
            list_name=args.get("list"),
            account=args.get("account"),
            notes=args.get("notes", ""),
            priority=args.get("priority", "none"),
            url=args.get("url", ""),
            recurrence=_recurrence(args.get("recurrence")),
        )
        return text(f"Added: {self._line(record)}. {_ALREADY}")

    async def _edit(self, args: dict[str, Any]) -> dict[str, Any]:
        changes = {key: args[key] for key in _EDIT_FIELDS if key in args}
        if "list" in args:
            changes["list_name"] = args["list"]
        if "recurrence" in args:
            changes["recurrence"] = Recurrence(**args["recurrence"])
        record = await self._book.edit(args["reminder_id"], **changes)
        return text(f"Edited: {self._line(record)}. {_ALREADY}")

    async def _done(self, args: dict[str, Any]) -> dict[str, Any]:
        record = await self._book.complete(args["reminder_id"])
        return text(f"Done: {self._line(record)}. {_ALREADY}")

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
        return text(_STAGED.format(id=action_id, owner=self._owner, readback=readback))

    async def _list_add(self, args: dict[str, Any]) -> dict[str, Any]:
        label = await self._book.add_list(args["name"], args.get("account"))
        return text(f"Added the list {label}.")

    async def _list_rename(self, args: dict[str, Any]) -> dict[str, Any]:
        label = await self._book.rename_list(
            args["name"], args["new_name"], args.get("account")
        )
        return text(f"Renamed the list to {label}.")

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
        return text(_STAGED.format(id=action_id, owner=self._owner, readback=readback))

    def _line(self, reminder: ReminderItem) -> str:
        when = _when(reminder, self._local)
        due = "no due time" if when is None else f"due {when}"
        line = f"id:{reminder.reminder_id} {reminder.title}, {due}, list {reminder.list_name}"
        if reminder.remind_ts is not None and reminder.remind_ts != reminder.due_ts:
            stamp = self._local(reminder.remind_ts).strftime("%Y-%m-%dT%H:%M")
            return f"{line}, alerts {stamp}"
        return line


def _count(args: dict[str, Any]) -> int:
    return args.get("n", 20)


def _recurrence(value: dict[str, Any] | None) -> Recurrence | None:
    return None if value is None else Recurrence(**value)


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


def _list_line(row: tuple[str, str, bool]) -> str:
    title, account, is_default = row
    mark = ", default" if is_default else ""
    return f"{title} ({account}){mark}"


def _one_list(
    rows: list[tuple[str, str, bool]], name: str, account: str | None
) -> tuple[str, str]:
    matches = [
        row for row in rows if row[0] == name and (account is None or row[1] == account)
    ]
    if len(matches) > 1:
        pairs = ", ".join(f"{row[0]} ({row[1]})" for row in matches)
        raise ValueError(
            f"More than one reminder list is named {name}; name the account: {pairs}."
        )
    if not matches:
        titles = ", ".join(row[0] for row in rows)
        raise ValueError(f"No reminder list is named {name}; the lists are {titles}.")
    return matches[0][0], matches[0][1]
