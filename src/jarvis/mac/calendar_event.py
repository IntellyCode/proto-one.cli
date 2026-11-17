from typing import Literal

from pydantic import BaseModel

from jarvis.mac.place import Place


class CalendarEvent(BaseModel):
    """One calendar event as EventKit holds it.

    `notes` and `location` are text the event's creator wrote. `attendees` holds each attendee's
    display name, or their email address when the name is empty. `alarms_min` holds each alarm's
    minutes before the start, `alarm_ts` each alarm's epoch moment, and `alarm_places` each
    place alarm as `arrive <place>` or `leave <place>`. `status` is the event's status, read from
    the event. `time_zone` is the event's IANA zone, empty for a floating event; `place` is its
    structured location with coordinates. `rule` is the repeat rule's text. `organizer` and
    `attendee_details` name each person with their address, and each attendee's role and reply.
    `alarm_kinds` holds each alarm's kind. `created_ts` and `modified_ts` are the creation and
    last change in epoch seconds; `external_id` is the identifier the event carries across
    devices and invitations. `detached` marks an occurrence changed apart from its series, and
    `birthday` an event of the birthdays calendar.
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
    time_zone: str = ""
    place: Place | None = None
    alarm_ts: list[float] = []
    alarm_places: list[str] = []
    rule: str = ""
    organizer: str = ""
    attendee_details: list[str] = []
    alarm_kinds: list[Literal["display", "sound", "procedure", "mail"]] = []
    created_ts: float | None = None
    modified_ts: float | None = None
    external_id: str = ""
    detached: bool = False
    birthday: bool = False
