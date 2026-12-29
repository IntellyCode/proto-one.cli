"""Calendar: calendars and events through EventKit."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool


def _tools(context: MacContext) -> list[Tool]:
    from jarvis.mac.calendar.calendar_book import CalendarBook
    from jarvis.mac.calendar.calendar_tools import CalendarTools

    book = CalendarBook(context.event_store, context.parse)
    return CalendarTools(
        book, context.owner, context.parse, context.local, context.addresses
    ).tools()


CALENDAR = App(
    switch="calendar",
    line="Calendar: calendars, events and their invitees; add, edit and delete events; "
    "create, rename and remove calendars.",
    look_line="Calendar: calendars, events and their invitees.",
    tools=_tools,
    windows={"Calendar": "com.apple.iCal"},
)
