"""Reminders: lists and reminders through EventKit, flags through the Reminders app."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAME = "Reminders"
BUNDLE = "com.apple.reminders"


def _tools(context: MacContext) -> list[Tool]:
    from jarvis.mac.reminders.reminder_book import ReminderBook
    from jarvis.mac.reminders.reminder_flags import ReminderFlags
    from jarvis.mac.reminders.reminders_tools import RemindersTools

    return RemindersTools(
        ReminderBook(context.event_store, context.parse),
        ReminderFlags(context.app(NAME, BUNDLE)),
        context.parse,
        context.local,
    ).tools()


REMINDERS = App(
    switch="calendar",
    line="Reminders: lists, open and completed reminders; add, edit, flag, complete and "
    "delete reminders and lists.",
    look_line="Reminders: lists, open and completed reminders.",
    tools=_tools,
    windows={NAME: BUNDLE},
)
