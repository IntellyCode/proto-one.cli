from typing import Literal

from pydantic import BaseModel


class ReminderItem(BaseModel):
    """One reminder as EventKit holds it.

    `due_ts` is the due time in epoch seconds, and an undated reminder carries None. `all_day`
    is true for an all-day due date. `start_ts` is the start date in epoch seconds, None without
    one. `alarm_ts` holds each alert's epoch moment, `alarms_min` each alert's minutes before the
    due time, and `alarm_places` each place alert as `arrive <place>` or `leave <place>`.
    `time_zone` is the reminder's IANA zone, empty for a floating reminder; `rule` is the repeat
    rule's text. `completed_ts`, `created_ts` and `modified_ts` are the completion, creation and
    last change in epoch seconds. `attendees` names the people of a shared list's reminder, and
    `external_id` is the identifier the reminder carries across devices.
    """

    reminder_id: str
    title: str
    due_ts: float | None
    list_name: str
    notes: str
    priority: Literal["none", "low", "medium", "high"] = "none"
    all_day: bool = False
    completed: bool = False
    recurring: bool = False
    url: str = ""
    start_ts: float | None = None
    location: str = ""
    time_zone: str = ""
    alarm_ts: list[float] = []
    alarms_min: list[int] = []
    alarm_places: list[str] = []
    rule: str = ""
    completed_ts: float | None = None
    created_ts: float | None = None
    modified_ts: float | None = None
    attendees: list[str] = []
    external_id: str = ""
