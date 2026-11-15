from typing import Literal

from pydantic import BaseModel


class CalendarEvent(BaseModel):
    """One calendar event as EventKit holds it.

    `notes` and `location` are text the event's creator wrote. `attendees` holds each attendee's
    display name, or their email address when the name is empty. `alarms_min` holds each alarm's
    minutes before the start. `status` is the event's status, read from the event.
    """

    event_id: str
    title: str
    start_ts: float
    end_ts: float
    all_day: bool
    calendar: str
    location: str
    notes: str
    recurring: bool = False
    url: str = ""
    availability: Literal["busy", "free", "tentative", "unavailable"] = "busy"
    attendees: list[str] = []
    alarms_min: list[int] = []
    status: Literal["none", "confirmed", "tentative", "cancelled"] = "none"
