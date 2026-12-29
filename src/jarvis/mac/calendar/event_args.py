"""The arguments of the tools that write an event, and of those that name one."""

from typing import Annotated, Literal

from pydantic import Field

from jarvis.mac.place import AlarmOn, PlaceArg
from jarvis.mac.recurrence import RecurrenceArg
from jarvis.tools import SHOWN, Args

DEFAULT_SOUND = "Basso"
Minutes = Annotated[int, Field(ge=0)]
EventId = Annotated[
    str, Field(description="The event's id, the one after `id:` that calendar_events wrote.")
]
Occurrence = Annotated[
    str,
    Field(
        description="The start of one occurrence, the ISO local date-time calendar_events "
        "printed after @, for example '2026-11-15T09:00'."
    ),
]
Span = Annotated[
    Literal["this", "future"],
    Field(
        description="this changes only the occurrence named; future changes it with every later "
        "one; this by default.",
        json_schema_extra=SHOWN,
    ),
]
Account = Annotated[
    str,
    Field(description="The account the calendar belongs to, for when two calendars share a name."),
]


class OneEvent(Args):
    """An event, or one occurrence of a repeating one, and how far a change reaches."""

    event_id: EventId
    occurrence: Occurrence = None
    span: Span = "this"


class EventFields(Args):
    """What adding and editing an event share."""

    all_day: bool = Field(False, description="True makes the event all day; false keeps the times.")
    location: str = Field("", description="Where it happens.")
    notes: str = Field("", description="What to keep about the event.")
    availability: Literal["busy", "free", "tentative", "unavailable"] = Field(
        "busy",
        description="What the event shows about the owner's time: busy, free, tentative or "
        "unavailable; busy by default.",
    )
    alarms_min: list[Minutes] = Field(
        [], description="The minutes before the start of each alert, for example [10, 60]."
    )
    alarm_kind: Literal["display", "sound", "mail"] = Field(
        "display",
        description="How each alert in alarms_min reaches the owner: a notice on screen, a "
        "notice with a sound, or an email to himself; display when left out.",
    )
    alarm_sound: str = Field(
        DEFAULT_SOUND,
        description="The sound of a sound alert, a system sound name such as 'Basso' or 'Glass'.",
    )
    alarm_email: str = Field(
        "",
        description="One of the owner's own addresses, for example 'alex@example.com', which "
        "receives the mail alerts; required when alarm_kind is 'mail'.",
    )
    alarm_at: list[str] = Field(
        [],
        description="The ISO local date-time of each alert at a clock time, for example "
        "['2026-11-14T18:00'].",
    )
    alarm_place: PlaceArg = None
    alarm_on: AlarmOn = "arrive"
    place: PlaceArg = None
    time_zone: str | None = Field(
        None,
        description="The event's time zone, an IANA name such as 'Europe/Berlin' or "
        "'America/New_York'; null makes the event float at the same clock time in every zone; "
        "the Mac's zone when left out.",
    )
    recurrence: RecurrenceArg = None


class AddEvent(EventFields):
    """A new event."""

    title: str = Field(description="The event's title.")
    start: str = Field(
        description="The start, an ISO local date-time, for example '2026-11-15T09:00'."
    )
    calendar: str = Field(description="The calendar's name, from calendar_calendars.")
    account: str = Field(None, description="The calendar's account, for two calendars of one name.")
    end: str = Field(
        None, description="The end, an ISO local date-time, for example '2026-11-15T10:00'."
    )
    url: str = Field(
        "",
        description="A link to keep with the event, for example 'https://example.com/agenda'.",
    )


class EditEvent(EventFields, OneEvent):
    """A change to an event: the fields given change, the others keep their value."""

    title: str = Field(None, description="The event's new title.")
    start: str = Field(None, description="The new start, an ISO local date-time.")
    end: str = Field(None, description="The new end, an ISO local date-time.")
    url: str = Field("", description="A link to keep with the event.")
    place: PlaceArg | None = None
    clear_recurrence: bool = Field(
        False, description="True takes the repeat rule away from the event."
    )
    calendar: str = Field(None, description="The calendar to move the event to.")
    account: Account = None
