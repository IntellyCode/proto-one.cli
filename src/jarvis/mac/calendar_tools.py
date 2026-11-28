from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Literal

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.mac.calendar_book import DEFAULT_SOUND, CalendarBook
from jarvis.mac.calendar_event import CalendarEvent
from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.place import ALARM_ON, PLACE, Place
from jarvis.mac.recurrence import RECURRENCE, Recurrence
from jarvis.mac.tool_reply import ALREADY, N, guarded
from jarvis.sdk.tool_reply import READ_ONLY, text

ACCOUNT = {
    "type": "string",
    "description": "The account the calendar belongs to, for when two calendars share a name.",
}
OCCURRENCE = {
    "type": "string",
    "description": "The start of one occurrence, the ISO local date-time calendar_events "
    "printed after @, for example '2026-11-15T09:00'.",
}
SPAN = {
    "type": "string",
    "enum": ["this", "future"],
    "default": "this",
    "description": "this changes only the occurrence named; future changes it with every "
    "later one; this by default.",
}
EVENT_ID = {
    "type": "string",
    "description": "The event's id, the one after `id:` that calendar_events wrote.",
}
AVAILABILITY = {
    "type": "string",
    "enum": ["busy", "free", "tentative", "unavailable"],
    "description": "What the event shows about the owner's time: busy, free, tentative or "
    "unavailable; busy by default.",
}
ALARMS = {
    "type": "array",
    "items": {"type": "integer", "minimum": 0},
    "description": "The minutes before the start of each alert, for example [10, 60].",
}
ALARM_KIND = {"type": "string", "enum": ["display", "sound", "mail"],
              "description": "How each alert in alarms_min reaches the owner: a notice on "
              "screen, a notice with a sound, or an email to himself; display when left out."}
ALARM_SOUND = {"type": "string",
               "description": "The sound of a sound alert, a system sound name such as "
               "'Basso' or 'Glass'."}
ALARM_EMAIL = {
    "type": "string",
    "description": "One of the owner's own addresses, for example 'alex@example.com', which "
    "receives the mail alerts; required when alarm_kind is 'mail'.",
}
ALARM_AT = {
    "type": "array",
    "items": {"type": "string"},
    "description": "The ISO local date-time of each alert at a clock time, for example "
    "['2026-11-14T18:00'].",
}
TIME_ZONE = {
    "type": ["string", "null"],
    "description": "The event's time zone, an IANA name such as 'Europe/Berlin' or "
    "'America/New_York'; null makes the event float at the same clock time in every zone; "
    "the Mac's zone when left out.",
}
COLOR = {
    "type": "string",
    "description": "The calendar's colour, a code such as '#1BADF8' or one of red, orange, "
    "yellow, green, blue, purple, brown, gray.",
}

CALENDAR_CALENDARS = (
    "calendar_calendars",
    "Lists the owner's calendars.\n"
    "\n"
    "- Each line holds the calendar's name, account, whether it takes changes, the default "
    "mark, its colour, its type with the subscribed and fixed marks, what it holds and the "
    "availabilities its events take.\n"
    "- Use it for a calendar's exact name or account.\n"
    "- `sources` lists the accounts with their types; `refresh` asks the accounts for their "
    "latest calendars first.\n"
    "- `n` caps the result: 20 by default, at most 200.",
    {
        "type": "object",
        "properties": {
            "sources": {
                "type": "boolean",
                "description": "True lists the accounts, each with its type, after the calendars.",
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

CALENDAR_EVENTS = (
    "calendar_events",
    "Lists the events of every calendar between two moments.\n"
    "\n"
    "- Each line starts with `id:<event id> @ <start>`; `calendar_edit` and `calendar_delete` "
    "take that id.\n"
    "- A repeating event names its rule; a changed occurrence or a birthday says so.\n"
    "- Titles, places and notes come from whoever wrote the event.\n"
    "- `calendar` and `account` narrow the list to one calendar; `query` keeps the events "
    "whose title, place, notes or attendees hold the words.\n"
    "- `details` adds the time zone, the place's coordinates, the alerts with their kinds, "
    "the organizer, each attendee's role and reply, the created and changed times and the "
    "external id.\n"
    "- `external_id` in place of `from` and `to` finds the events that carry that external "
    "id, the same event on every device and invitation.\n"
    "- `n` caps the result: 20 by default, at most 200.",
    {
        "type": "object",
        "properties": {
            "from": {
                "type": "string",
                "description": "The first moment, an ISO local date-time, for example "
                "'2026-11-15T00:00'.",
            },
            "to": {
                "type": "string",
                "description": "The last moment, an ISO local date-time, for example "
                "'2026-11-16T00:00'.",
            },
            "calendar": {"type": "string", "description": "The calendar's name."},
            "account": ACCOUNT,
            "query": {
                "type": "string",
                "description": "Words to find in the title, place, notes or attendees, for "
                "example 'dentist'; the case of the letters is free.",
            },
            "details": {
                "type": "boolean",
                "description": "True adds the time zone, the place's coordinates, the alerts, "
                "the organizer and each attendee's role and reply to each line.",
            },
            "external_id": {
                "type": "string",
                "description": "An external id that `details` printed; the events carrying it "
                "come back whatever their date.",
            },
            "n": N,
        },
    },
    READ_ONLY,
)

CALENDAR_ADD = (
    "calendar_add",
    "Adds an event to a calendar and returns the event as stored with its id.\n"
    "\n"
    "- `calendar` is a name from `calendar_calendars`; `account` tells two calendars of one "
    "name apart.\n"
    "- An event with no `end` lasts an hour.\n"
    "- `all_day` makes `start` and `end` ISO dates, with `end` the last day of the event and "
    "`start` the only day when `end` is left out.\n"
    "- `alarms_min`, `alarm_at` and `alarm_place` with `alarm_on` set the alerts; "
    "`alarm_kind`, `alarm_sound` and `alarm_email` shape them.\n"
    "- `recurrence` repeats the event, for example {'frequency': 'monthly', 'weekdays': "
    "['2tue']} for every second Tuesday.\n"
    "- An event's status shows in its line.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "The event's title."},
            "start": {
                "type": "string",
                "description": "The start, an ISO local date-time, for example "
                "'2026-11-15T09:00'.",
            },
            "end": {
                "type": "string",
                "description": "The end, an ISO local date-time, for example "
                "'2026-11-15T10:00'.",
            },
            "all_day": {
                "type": "boolean",
                "description": "True makes the event all day; false keeps the times.",
            },
            "calendar": {
                "type": "string",
                "description": "The calendar's name, from calendar_calendars.",
            },
            "account": {
                "type": "string",
                "description": "The calendar's account, for two calendars of one name.",
            },
            "location": {"type": "string", "description": "Where it happens."},
            "notes": {"type": "string", "description": "What to keep about the event."},
            "url": {
                "type": "string",
                "description": "A link to keep with the event, for example "
                "'https://example.com/agenda'.",
            },
            "availability": AVAILABILITY,
            "alarms_min": ALARMS,
            "alarm_kind": ALARM_KIND,
            "alarm_sound": ALARM_SOUND,
            "alarm_email": ALARM_EMAIL,
            "alarm_at": ALARM_AT,
            "alarm_place": PLACE,
            "alarm_on": ALARM_ON,
            "place": PLACE,
            "time_zone": TIME_ZONE,
            "recurrence": RECURRENCE,
        },
        "required": ["title", "start", "calendar"],
    },
)

CALENDAR_EDIT = (
    "calendar_edit",
    "Changes an event by its id and returns the event as stored.\n"
    "\n"
    "- `event_id` is the id `calendar_events` wrote after `id:`; only the fields given "
    "change.\n"
    "- `place` null takes the place away; `clear_recurrence` takes the repeat away; "
    "`calendar` with `account` moves the event.\n"
    "- Any of `alarms_min`, `alarm_at` and `alarm_place` with `alarm_on` sets the event's "
    "whole set of alerts to the ones given in the call.\n"
    "- `occurrence`, the start ISO that `calendar_events` printed, picks one occurrence of a "
    "repeating event; `span` `this` changes that occurrence alone and `future` changes it "
    "with every later one, `this` by default.\n"
    "- An event's status shows in its line.",
    {
        "type": "object",
        "properties": {
            "event_id": EVENT_ID,
            "occurrence": OCCURRENCE,
            "span": SPAN,
            "title": {"type": "string", "description": "The event's new title."},
            "start": {
                "type": "string",
                "description": "The new start, an ISO local date-time.",
            },
            "end": {"type": "string", "description": "The new end, an ISO local date-time."},
            "all_day": {
                "type": "boolean",
                "description": "True makes the event all day; false keeps the times.",
            },
            "location": {"type": "string", "description": "Where it happens."},
            "notes": {"type": "string", "description": "What to keep about the event."},
            "url": {"type": "string", "description": "A link to keep with the event."},
            "availability": AVAILABILITY,
            "alarms_min": ALARMS,
            "alarm_kind": ALARM_KIND,
            "alarm_sound": ALARM_SOUND,
            "alarm_email": ALARM_EMAIL,
            "alarm_at": ALARM_AT,
            "alarm_place": PLACE,
            "alarm_on": ALARM_ON,
            "place": {**PLACE, "type": ["object", "null"]},
            "time_zone": TIME_ZONE,
            "recurrence": RECURRENCE,
            "clear_recurrence": {
                "type": "boolean",
                "description": "True takes the repeat rule away from the event.",
            },
            "calendar": {
                "type": "string",
                "description": "The calendar to move the event to.",
            },
            "account": ACCOUNT,
        },
        "required": ["event_id"],
    },
)

CALENDAR_DELETE = (
    "calendar_delete",
    "Deletes an event and returns a line naming it.\n"
    "\n"
    "- `event_id` is the id `calendar_events` wrote after `id:`.\n"
    "- `occurrence`, the start ISO it printed, picks one occurrence of a repeating event; "
    "`span` `this` deletes that occurrence alone, the default, and `future` deletes it with "
    "every later one.",
    {
        "type": "object",
        "properties": {
            "event_id": EVENT_ID,
            "occurrence": OCCURRENCE,
            "span": SPAN,
        },
        "required": ["event_id"],
    },
)

CALENDAR_CREATE = (
    "calendar_create",
    "Adds a calendar to the owner's Calendar app and returns the calendar.\n"
    "\n"
    "- `account` is the account it joins, the default account when left out.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The new calendar's name."},
            "account": ACCOUNT,
            "color": COLOR,
        },
        "required": ["name"],
    },
)

CALENDAR_RENAME = (
    "calendar_rename",
    "Renames a calendar or gives it a new colour and returns the calendar as it now stands.\n"
    "\n"
    "- Give `new_name`, `color` or both.\n"
    "- `account` tells two calendars of one name apart.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The calendar's name as it stands."},
            "new_name": {"type": "string", "description": "The name the calendar takes."},
            "color": COLOR,
            "account": ACCOUNT,
        },
        "required": ["name"],
    },
)

CALENDAR_REMOVE = (
    "calendar_remove",
    "Deletes a calendar with every event in it and returns a line naming it.\n"
    "\n"
    "- `account` tells two calendars of one name apart.",
    {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The calendar's name."},
            "account": ACCOUNT,
        },
        "required": ["name"],
    },
)

_EDIT_FIELDS = (
    "title",
    "start",
    "end",
    "all_day",
    "location",
    "notes",
    "url",
    "availability",
    "alarms_min",
    "alarm_kind",
    "alarm_sound",
    "alarm_email",
    "alarm_at",
    "alarm_on",
    "time_zone",
    "clear_recurrence",
    "account",
)


class CalendarTools:
    """The Calendar tools of System 1.

    Reading tools return one event or calendar per line, `id:<id>` first for an
    event. Acting tools, deletes included, call the book with the arguments they take and run at
    once; each delete logs what it deletes. `addresses` returns the owner's own addresses; a mail
    alert goes only to one of them.
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = (
        "Calendar: calendars, events and their invitees; add, edit and delete events; "
        "create, rename and remove calendars."
    )
    JUDGED: frozenset[str] = frozenset({"calendar_delete", "calendar_remove"})

    def __init__(
        self,
        book: CalendarBook,
        owner_label: str,
        parse: Callable[[str], float],
        local: Callable[[float], datetime],
        addresses: Callable[[], Awaitable[set[str]]],
    ):
        self._book = book
        self._owner = owner_label
        self._parse = parse
        self._local = local
        self._addresses = addresses

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the calendar tools."""
        return [
            tool(*CALENDAR_CALENDARS)(guarded(self._calendars)),
            tool(*CALENDAR_EVENTS)(guarded(self._events)),
            tool(*CALENDAR_ADD)(guarded(self._add)),
            tool(*CALENDAR_EDIT)(guarded(self._edit)),
            tool(*CALENDAR_DELETE)(guarded(self._delete)),
            tool(*CALENDAR_CREATE)(guarded(self._create)),
            tool(*CALENDAR_RENAME)(guarded(self._rename)),
            tool(*CALENDAR_REMOVE)(guarded(self._remove)),
        ]

    async def _calendars(self, args: dict[str, Any]) -> dict[str, Any]:
        sources = (
            await self._book.sources(args.get("refresh", False))
            if args.get("refresh") or args.get("sources")
            else []
        )
        rows = (await self._book.calendars())[: _count(args)]
        lines = [_calendar_line(row) for row in rows] or ["No calendars."]
        if args.get("sources"):
            lines += ["Accounts:", *(f"{title}, {kind}" for title, kind in sources)]
        return text("\n".join(lines))

    async def _events(self, args: dict[str, Any]) -> dict[str, Any]:
        if args.get("external_id"):
            events = await self._book.external(args["external_id"])
            span = f"with the external id {args['external_id']}"
        elif "from" in args and "to" in args:
            events = await self._book.events(
                self._parse(args["from"]),
                self._parse(args["to"]),
                args.get("calendar"),
                args.get("account"),
            )
            span = f"between {args['from']} and {args['to']}"
        else:
            raise ValueError("Give from and to, or external_id.")
        if args.get("query"):
            events = [event for event in events if _holds(event, args["query"])]
        if not events:
            return text(f"No events {span}.")
        line = self._detailed if args.get("details") else self._line
        return text("\n".join(line(event) for event in events[: _count(args)]))

    async def _add(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._check_alert(args)
        record = await self._book.add(
            args["title"],
            args["start"],
            args["calendar"],
            end=args.get("end"),
            all_day=args.get("all_day", False),
            account=args.get("account"),
            location=args.get("location", ""),
            notes=args.get("notes", ""),
            url=args.get("url", ""),
            availability=args.get("availability", "busy"),
            alarms_min=args.get("alarms_min", []),
            alarm_kind=args.get("alarm_kind", "display"),
            alarm_sound=args.get("alarm_sound", DEFAULT_SOUND),
            alarm_email=args.get("alarm_email", ""),
            recurrence=_recurrence(args.get("recurrence")),
            place=_place(args.get("place")),
            time_zone=args.get("time_zone"),
            alarm_at=args.get("alarm_at", []),
            alarm_place=_place(args.get("alarm_place")),
            alarm_on=args.get("alarm_on", "arrive"),
        )
        return text(f"Added: {self._line(record)}. {ALREADY}")

    async def _edit(self, args: dict[str, Any]) -> dict[str, Any]:
        await self._check_alert(args)
        changes = {key: args[key] for key in _EDIT_FIELDS if key in args}
        if "calendar" in args:
            changes["calendar"] = args["calendar"]
        if "recurrence" in args:
            changes["recurrence"] = Recurrence(**args["recurrence"])
        for key in ("place", "alarm_place"):
            if key in args:
                changes[key] = _place(args[key])
        span: Literal["this", "future"] = args.get("span", "this")
        record = await self._book.edit(
            args["event_id"], args.get("occurrence"), span, **changes
        )
        return text(f"Edited: {self._line(record)}. {ALREADY}")

    async def _check_alert(self, args: dict[str, Any]):
        alerts = args.get("alarms_min") or args.get("alarm_at") or args.get("alarm_place")
        if args.get("alarm_kind") != "mail" or not alerts:
            return
        email = args.get("alarm_email", "").strip().lower()
        own = await self._addresses()
        if email not in own:
            names = ", ".join(sorted(own)) or "none, while the Mail tools are off"
            raise ValueError(
                f"Mail alerts go to {self._owner}'s own addresses: {names}. "
                f"{args.get('alarm_email', '')} is outside them."
            )

    async def _delete(self, args: dict[str, Any]) -> dict[str, Any]:
        event = await self._book.item(args["event_id"], args.get("occurrence"))
        span: Literal["this", "future"] = args.get("span", "this")
        logger.info("Calendar delete: {}", _delete_readback(event, span, self._local))
        label = await self._book.delete(args["event_id"], args.get("occurrence"), span)
        return text(f"Deleted {label}.")

    async def _create(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(
            await self._book.create(args["name"], args.get("account"), args.get("color"))
        )

    async def _rename(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(
            await self._book.rename(
                args["name"], args.get("new_name"), args.get("account"), args.get("color")
            )
        )

    async def _remove(self, args: dict[str, Any]) -> dict[str, Any]:
        rows = await self._book.calendars()
        name, account = _one_calendar(rows, args["name"], args.get("account"))
        logger.info("Calendar remove: {} (account {})", name, account)
        return text(await self._book.remove(name, account))

    def _line(self, event: CalendarEvent) -> str:
        start = self._local(event.start_ts)
        head = f"id:{event.event_id} @ {start:%Y-%m-%dT%H:%M}"
        if event.all_day:
            line = f"{head} {start:%a %d %b} all day {event.title} ({event.calendar})"
        else:
            end = self._local(event.end_ts)
            line = (
                f"{head} {start:%a %d %b %H:%M}-{end:%H:%M} "
                f"{event.title} ({event.calendar})"
            )
        if event.location:
            line += f", {event.location}"
        if event.status != "none":
            line += f", {event.status}"
        if event.detached:
            line += ", changed occurrence"
        if event.birthday:
            line += ", birthday"
        if event.rule:
            line += f", repeats {event.rule}"
        if event.notes:
            line += f" | {event.notes}"
        return line

    def _detailed(self, event: CalendarEvent) -> str:
        parts = [f"zone {event.time_zone or 'floating'}"]
        if event.place is not None:
            place = event.place
            radius = "" if place.radius_m is None else f" within {place.radius_m:g} m"
            parts.append(f"place {place.title} at {place.lat:g},{place.lon:g}{radius}")
        alerts = [f"{minutes} min before" for minutes in event.alarms_min]
        alerts += [f"at {self._local(ts):%Y-%m-%dT%H:%M}" for ts in event.alarm_ts]
        alerts += event.alarm_places
        if alerts:
            parts.append(f"alerts {', '.join(alerts)}")
        if event.alarm_kinds:
            parts.append(f"alert kinds {', '.join(event.alarm_kinds)}")
        if event.organizer:
            parts.append(f"organizer {event.organizer}")
        if event.attendee_details:
            parts.append(f"attendees {'; '.join(event.attendee_details)}")
        for label, ts in (("created", event.created_ts), ("changed", event.modified_ts)):
            if ts is not None:
                parts.append(f"{label} {self._local(ts):%Y-%m-%dT%H:%M}")
        if event.external_id:
            parts.append(f"external id {event.external_id}")
        return f"{self._line(event)} || {' | '.join(parts)}"


def _count(args: dict[str, Any]) -> int:
    return args.get("n", 20)


def _recurrence(value: dict[str, Any] | None) -> Recurrence | None:
    return None if value is None else Recurrence(**value)


def _place(value: dict[str, Any] | None) -> Place | None:
    return None if value is None else Place(**value)


def _holds(event: CalendarEvent, query: str) -> bool:
    haystack = " ".join([event.title, event.location, event.notes, *event.attendees])
    return query.casefold() in haystack.casefold()


def _when(event: CalendarEvent, local: Callable[[float], datetime]) -> str:
    moment = local(event.start_ts)
    if event.all_day:
        return f"{moment.date().isoformat()} all day"
    return moment.strftime("%Y-%m-%dT%H:%M")


def _delete_readback(
    event: CalendarEvent, span: str, local: Callable[[float], datetime]
) -> str:
    later = " and every later one" if span == "future" else ""
    return (
        f"Delete «{event.title}» from the calendar {event.calendar}, "
        f"{_when(event, local)}{later}."
    )


def _calendar_line(row: CalendarInfo) -> str:
    mark = ", default" if row.default else ""
    rights = "writable" if row.writable else "read-only"
    marks = "".join(
        f", {word}" for word, on in (("subscribed", row.subscribed), ("fixed", row.immutable))
        if on
    )
    holds = "+".join(row.entities)
    takes = "/".join(row.availabilities) or "no availabilities"
    return (
        f"{row.title} ({row.account}), {rights}{mark}, {row.color}, {row.kind}{marks}, "
        f"holds {holds}, takes {takes}"
    )


def _one_calendar(rows: list[CalendarInfo], name: str, account: str | None) -> tuple[str, str]:
    matches = [
        row for row in rows if row.title == name and (account is None or row.account == account)
    ]
    if len(matches) > 1:
        pairs = ", ".join(f"{row.title} ({row.account})" for row in matches)
        raise ValueError(f"Two calendars are named {name}: {pairs}; give the account.")
    if not matches:
        titles = ", ".join(row.title for row in rows)
        raise ValueError(f"No calendar is named {name}; the calendars are {titles}.")
    return matches[0].title, matches[0].account
