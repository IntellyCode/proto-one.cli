from typing import Literal

from pydantic import BaseModel


class ReminderItem(BaseModel):
    """One reminder as EventKit holds it.

    `due_ts` is the due time in epoch seconds, and an undated reminder carries None. `all_day`
    is true for an all-day due date. `remind_ts` is the moment the reminder alerts, in epoch
    seconds, None without an alert.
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
    remind_ts: float | None = None
