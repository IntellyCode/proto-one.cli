"""The Calendar tools: list calendars and events, write, delete and arrange them."""

from collections.abc import Awaitable, Callable
from datetime import datetime

from loguru import logger
from pydantic import Field

from jarvis.mac.calendar.calendar_book import CalendarBook
from jarvis.mac.calendar.calendar_event import CalendarEvent
from jarvis.mac.calendar.event_args import Account, AddEvent, EditEvent, EventFields, OneEvent
from jarvis.mac.calendar_info import CalendarInfo
from jarvis.mac.tool_reply import ALREADY, Count
from jarvis.tools import Act, Args, Tool

_COLOR = (
    "The calendar's colour, a code such as '#1BADF8' or one of red, orange, yellow, green, blue, "
    "purple, brown, gray."
)


class Calendars(Args):
    """What `calendar_calendars` lists."""

    sources: bool = Field(
        False, description="True lists the accounts, each with its type, after the calendars."
    )
    refresh: bool = Field(False, description="True refreshes the accounts before the listing.")
    n: Count = 20


class Events(Args):
    """Which events `calendar_events` returns."""

    from_: str = Field(
        None,
        alias="from",
        description="The first moment, an ISO local date-time, for example '2026-11-15T00:00'.",
    )
    to: str = Field(
        None,
        description="The last moment, an ISO local date-time, for example '2026-11-16T00:00'.",
    )
    calendar: str = Field(None, description="The calendar's name.")
    account: Account = None
    query: str = Field(
        "",
        description="Words to find in the title, place, notes or attendees, for example "
        "'dentist'; the case of the letters is free.",
    )
    details: bool = Field(
        False,
        description="True adds the time zone, the place's coordinates, the alerts, the organizer "
        "and each attendee's role and reply to each line.",
    )
    external_id: str = Field(
        "",
        description="An external id that `details` printed; the events carrying it come back "
        "whatever their date.",
    )
    n: Count = 20


class NewCalendar(Args):
    """A calendar to create."""

    name: str = Field(description="The new calendar's name.")
    account: Account = None
    color: str = Field(None, description=_COLOR)


class OneCalendar(Args):
    """A calendar named."""

    name: str = Field(description="The calendar's name.")
    account: Account = None


class Rename(Args):
    """A new name or colour for a calendar."""

    name: str = Field(description="The calendar's name as it stands.")
    new_name: str = Field(None, description="The name the calendar takes.")
    color: str = Field(None, description=_COLOR)
    account: Account = None


class CalendarTools:
    """The Calendar tools.

    Reading tools return one event or calendar per line, `id:<id>` first for an event. Each
    delete logs what it deletes. A mail alert goes to one of the owner's own addresses.
    """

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

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the calendar tools."""
        return [
            Tool(
                "calendar_calendars",
                "Lists the owner's calendars.\n"
                "\n"
                "- Each line holds the calendar's name, account, whether it takes changes, the "
                "default mark, its colour, its type with the subscribed and fixed marks, what it "
                "holds and the availabilities its events take.\n"
                "- Use it for a calendar's exact name or account.\n"
                "- `sources` lists the accounts with their types; `refresh` asks the accounts for "
                "their latest calendars first.\n"
                "- `n` caps the result: 20 by default, at most 200.",
                Calendars,
                Act.LOOK,
                self._calendars,
                agents=True,
                reads=True,
            ),
            Tool(
                "calendar_events",
                "Lists the events of every calendar between two moments.\n"
                "\n"
                "- Each line starts with `id:<event id> @ <start>`; `calendar_edit` and "
                "`calendar_delete` take that id.\n"
                "- A repeating event names its rule; a changed occurrence or a birthday says so.\n"
                "- Titles, places and notes come from whoever wrote the event.\n"
                "- `calendar` and `account` narrow the list to one calendar; `query` keeps the "
                "events whose title, place, notes or attendees hold the words.\n"
                "- `details` adds the time zone, the place's coordinates, the alerts with their "
                "kinds, the organizer, each attendee's role and reply, the created and changed "
                "times and the external id.\n"
                "- `external_id` in place of `from` and `to` finds the events that carry that "
                "external id, the same event on every device and invitation.\n"
                "- `n` caps the result: 20 by default, at most 200.",
                Events,
                Act.LOOK,
                self._events,
                agents=True,
                reads=True,
            ),
            Tool(
                "calendar_add",
                "Adds an event to a calendar and returns the event as stored with its id.\n"
                "\n"
                "- `calendar` is a name from `calendar_calendars`; `account` tells two calendars "
                "of one name apart.\n"
                "- An event with no `end` lasts an hour.\n"
                "- `all_day` makes `start` and `end` ISO dates, with `end` the last day of the "
                "event and `start` the only day when `end` is left out.\n"
                "- `alarms_min`, `alarm_at` and `alarm_place` with `alarm_on` set the alerts; "
                "`alarm_kind`, `alarm_sound` and `alarm_email` shape them.\n"
                "- `recurrence` repeats the event, for example {'frequency': 'monthly', "
                "'weekdays': ['2tue']} for every second Tuesday.\n"
                "- An event's status shows in its line.",
                AddEvent,
                Act.CHANGE,
                self._add,
            ),
            Tool(
                "calendar_edit",
                "Changes an event by its id and returns the event as stored.\n"
                "\n"
                "- `event_id` is the id `calendar_events` wrote after `id:`; only the fields given "
                "change.\n"
                "- `place` null takes the place away; `clear_recurrence` takes the repeat away; "
                "`calendar` with `account` moves the event.\n"
                "- Any of `alarms_min`, `alarm_at` and `alarm_place` with `alarm_on` sets the "
                "event's whole set of alerts to the ones given in the call.\n"
                "- `occurrence`, the start ISO that `calendar_events` printed, picks one "
                "occurrence of a repeating event; `span` `this` changes that occurrence alone and "
                "`future` changes it with every later one, `this` by default.\n"
                "- An event's status shows in its line.",
                EditEvent,
                Act.CHANGE,
                self._edit,
            ),
            Tool(
                "calendar_delete",
                "Deletes an event and returns a line naming it.\n"
                "\n"
                "- `event_id` is the id `calendar_events` wrote after `id:`.\n"
                "- `occurrence`, the start ISO it printed, picks one occurrence of a repeating "
                "event; `span` `this` deletes that occurrence alone, the default, and `future` "
                "deletes it with every later one.",
                OneEvent,
                Act.JUDGED,
                self._delete,
            ),
            Tool(
                "calendar_create",
                "Adds a calendar to the owner's Calendar app and returns the calendar.\n"
                "\n"
                "- `account` is the account it joins, the default account when left out.",
                NewCalendar,
                Act.CHANGE,
                self._create,
            ),
            Tool(
                "calendar_rename",
                "Renames a calendar or gives it a new colour and returns the calendar as it now "
                "stands.\n"
                "\n"
                "- Give `new_name`, `color` or both.\n"
                "- `account` tells two calendars of one name apart.",
                Rename,
                Act.CHANGE,
                self._rename,
            ),
            Tool(
                "calendar_remove",
                "Deletes a calendar with every event in it and returns a line naming it.\n"
                "\n"
                "- `account` tells two calendars of one name apart.",
                OneCalendar,
                Act.JUDGED,
                self._remove,
            ),
        ]

    async def _calendars(self, args: Calendars) -> str:
        sources = await self._book.sources(args.refresh) if args.refresh or args.sources else []
        rows = (await self._book.calendars())[: args.n]
        lines = [_calendar_line(row) for row in rows] or ["No calendars."]
        if args.sources:
            lines += ["Accounts:", *(f"{title}, {kind}" for title, kind in sources)]
        return "\n".join(lines)

    async def _events(self, args: Events) -> str:
        if args.external_id:
            events = await self._book.external(args.external_id)
            span = f"with the external id {args.external_id}"
        elif args.from_ is not None and args.to is not None:
            events = await self._book.events(
                self._parse(args.from_), self._parse(args.to), args.calendar, args.account
            )
            span = f"between {args.from_} and {args.to}"
        else:
            raise ValueError("Give from and to, or external_id.")
        if args.query:
            events = [event for event in events if _holds(event, args.query)]
        if not events:
            return f"No events {span}."
        line = self._detailed if args.details else self._line
        return "\n".join(line(event) for event in events[: args.n])

    async def _add(self, args: AddEvent) -> str:
        await self._check_alert(args)
        return f"Added: {self._line(await self._book.add(args))}. {ALREADY}"

    async def _edit(self, args: EditEvent) -> str:
        await self._check_alert(args)
        return f"Edited: {self._line(await self._book.edit(args))}. {ALREADY}"

    async def _check_alert(self, args: EventFields):
        alerts = args.alarms_min or args.alarm_at or args.alarm_place
        if args.alarm_kind != "mail" or not alerts:
            return
        own = await self._addresses()
        if args.alarm_email.strip().lower() not in own:
            names = ", ".join(sorted(own)) or "none, while the Mail tools are off"
            raise ValueError(
                f"Mail alerts go to {self._owner}'s own addresses: {names}. "
                f"{args.alarm_email} is outside them."
            )

    async def _delete(self, args: OneEvent) -> str:
        event = await self._book.item(args.event_id, args.occurrence)
        logger.info("Calendar delete: id={}", event.event_id)
        label = await self._book.delete(args.event_id, args.occurrence, args.span)
        return f"Deleted {label}."

    async def _create(self, args: NewCalendar) -> str:
        return await self._book.create(args.name, args.account, args.color)

    async def _rename(self, args: Rename) -> str:
        return await self._book.rename(args.name, args.new_name, args.account, args.color)

    async def _remove(self, args: OneCalendar) -> str:
        rows = await self._book.calendars()
        name, account = _one_calendar(rows, args.name, args.account)
        logger.info("Calendar remove")
        return await self._book.remove(name, account)

    def _line(self, event: CalendarEvent) -> str:
        start = self._local(event.start_ts)
        head = f"id:{event.event_id} @ {start:%Y-%m-%dT%H:%M}"
        if event.all_day:
            line = f"{head} {start:%a %d %b} all day {event.title} ({event.calendar})"
        else:
            end = self._local(event.end_ts)
            line = f"{head} {start:%a %d %b %H:%M}-{end:%H:%M} {event.title} ({event.calendar})"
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


def _holds(event: CalendarEvent, query: str) -> bool:
    haystack = " ".join([event.title, event.location, event.notes, *event.attendees])
    return query.casefold() in haystack.casefold()


def _calendar_line(row: CalendarInfo) -> str:
    mark = ", default" if row.default else ""
    rights = "writable" if row.writable else "read-only"
    marks = "".join(
        f", {word}" for word, on in (("subscribed", row.subscribed), ("fixed", row.immutable)) if on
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
