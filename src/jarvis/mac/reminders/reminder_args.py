"""The arguments of the tools that write a reminder, and of those that name one."""

from typing import Annotated, Literal

from pydantic import Field

from jarvis.mac.place import AlarmOn, PlaceArg
from jarvis.mac.recurrence import RecurrenceArg
from jarvis.tools import Args

Minutes = Annotated[int, Field(ge=0)]
ReminderId = Annotated[
    str, Field(description="The reminder's id, the one after `id:` that reminders_open wrote.")
]
Account = Annotated[
    str, Field(description="The account the list belongs to, for when two lists share a name.")
]


class OneReminder(Args):
    """A reminder named by its id."""

    reminder_id: ReminderId


class ReminderFields(Args):
    """What adding and editing a reminder share."""

    due: str = Field(
        None,
        description="When it is due, an ISO local date-time, for example '2026-11-15T17:00'; the "
        "reminder alerts at that moment.",
    )
    due_date: str = Field(
        None,
        description="The day it is due, an ISO date, for example '2026-11-15'; a day without a "
        "time.",
    )
    remind_at: str | list[str] = Field(
        None,
        description="When the reminder alerts, one ISO local date-time or a list of them, for "
        "example '2026-11-15T08:30' or ['2026-11-14T18:00', '2026-11-15T08:30']; the due time "
        "when no alert is given.",
    )
    alarms_min: list[Minutes] = Field(
        [], description="The minutes before the due time of each alert, for example [60, 1440]."
    )
    alarm_place: PlaceArg = None
    alarm_on: AlarmOn = "arrive"
    start: str = Field(
        None,
        description="When the owner can start on it, an ISO date such as '2026-11-13' or a "
        "date-time such as '2026-11-13T09:00'.",
    )
    location: str = Field("", description="Where it happens, as text.")
    time_zone: str = Field(
        None, description="The reminder's time zone, an IANA name such as 'Europe/Berlin'."
    )
    account: Account = None
    notes: str = Field("", description="What to keep about the reminder.")
    priority: Literal["none", "low", "medium", "high"] = Field(
        "none", description="How urgent it is: none, low, medium or high; none by default."
    )
    url: str = Field(
        "", description="A link to keep with it, for example 'https://example.com/lease'."
    )
    recurrence: RecurrenceArg = None


class AddReminder(ReminderFields):
    """A new reminder."""

    title: str = Field(description="What to be reminded of.")
    list_name: str = Field(
        None,
        alias="list",
        description="The reminder list's name; the default list when left out.",
    )


class EditReminder(ReminderFields, OneReminder):
    """A change to a reminder: the fields given change, the others keep their value."""

    title: str = Field(None, description="The reminder's new title.")
    list_name: str = Field(
        None, alias="list", description="The reminder list to move the reminder to."
    )
    clear_due: bool = Field(False, description="True takes the due date away from the reminder.")
    clear_remind: bool = Field(False, description="True takes every alert away from the reminder.")
    clear_start: bool = Field(
        False, description="True takes the start date away from the reminder."
    )
    completed: bool = Field(None, description="True marks the reminder done; false opens it again.")
    completed_at: str = Field(
        None,
        description="When it was done, an ISO local date-time, for example '2026-11-14T18:30'.",
    )
    clear_recurrence: bool = Field(
        False, description="True takes the repeat rule away from the reminder."
    )
