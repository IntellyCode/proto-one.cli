from typing import Literal

from pydantic import BaseModel


class CalendarInfo(BaseModel):
    """One calendar or reminder list as the listing tools show it.

    `account` is the source's title, `writable` whether the calendar takes changes, `default`
    whether new items land in it, and `color` its `#RRGGBB` code. `kind` is the calendar's
    type; `subscribed` marks a subscribed calendar and `immutable` one whose own settings stay
    fixed. `entities` names what it holds, and `availabilities` the availabilities its events
    take.
    """

    title: str
    account: str
    writable: bool
    default: bool
    color: str
    kind: Literal["local", "caldav", "exchange", "subscription", "birthday"] = "local"
    subscribed: bool = False
    immutable: bool = False
    entities: list[Literal["events", "reminders"]] = []
    availabilities: list[Literal["busy", "free", "tentative", "unavailable"]] = []
