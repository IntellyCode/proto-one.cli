import inspect
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from jarvis.mac.app_front_tools import AppFrontTools
from jarvis.mac.books_tools import BooksTools
from jarvis.mac.calendar.calendar_tools import CalendarTools
from jarvis.mac.iwork_tools import IWorkTools
from jarvis.mac.mac_tools import MacTools
from jarvis.mac.mail.draft_tools import DraftTools
from jarvis.mac.mail.mailbox_tools import MailboxTools
from jarvis.mac.mail.message_tools import MessageTools
from jarvis.mac.mail.settings_tools import SettingsTools
from jarvis.mac.music_tools import MusicTools
from jarvis.mac.reminders.reminders_tools import RemindersTools
from jarvis.mac.safari.safari_tools import SafariTools
from jarvis.mac.screen_tools import ScreenTools
from jarvis.mac.spotify.spotify_tools import SpotifyTools
from jarvis.mac.terminal.terminal_tools import TerminalTools
from jarvis.mac.whatsapp_tools import WhatsAppTools
from jarvis.tools import Act, SendApproval, Tool
from jarvis.tools.reply import EMPTY_SCHEMA, text
from tests.fakes.served import served


class FakeTyper:
    """Stand-in for `TextTyper` that records each copy and each paste into the front app."""

    def __init__(self):
        self.copied: list[str] = []
        self.pasted: list[str] = []

    async def copy(self, words: str):
        """Records the text."""
        self.copied.append(words)

    async def put_front(self, words: str) -> str:
        """Records the text and returns a line."""
        self.pasted.append(words)
        return "Pasted."


class FakeSet:
    """A tool set holding one tool per name, each answering its own name."""

    def __init__(self, *names: str, summary: str = ""):
        self._names = names
        self.SUMMARY = summary

    def tools(self) -> list[Any]:
        """Returns a fresh tool per name."""
        return [Tool(name, name, EMPTY_SCHEMA, Act.LOOK, _answer(name)) for name in self._names]


def _answer(name: str) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    async def run(args: dict[str, Any]) -> dict[str, Any]:
        return text(name)

    return run


def screen(typer: FakeTyper) -> ScreenTools:
    return ScreenTools(SimpleNamespace(), SimpleNamespace(), typer, "the owner")


def test_summary_lists_the_lines_of_the_sets_in_order_and_skips_empty_ones():
    hands = MacTools(
        [FakeSet(summary="Mail: mail."), FakeSet(summary=""), FakeSet(summary="Music: songs.")]
    )
    assert hands.summary() == ["- Mail: mail.", "- Music: songs."]


TOOL_SETS = [
    AppFrontTools,
    BooksTools,
    CalendarTools,
    IWorkTools,
    DraftTools,
    MailboxTools,
    MessageTools,
    SettingsTools,
    MusicTools,
    RemindersTools,
    SafariTools,
    ScreenTools,
    SpotifyTools,
    TerminalTools,
    WhatsAppTools,
]


def built(tool_set, **given) -> list[Tool]:
    """Returns the tools of `tool_set` over stand-ins, with `given` in place of named ones."""
    parameters = inspect.signature(tool_set).parameters
    return tool_set(**{name: given.get(name, MagicMock()) for name in parameters}).tools()


def of_act(act: Act) -> set[str]:
    return {t.name for tool_set in TOOL_SETS for t in built(tool_set) if t.act is act}


def test_the_judged_tools_are_the_deletes_the_calls_and_the_code_runners():
    assert of_act(Act.JUDGED) == {
        "terminal_run",
        "terminal_type",
        "safari_js",
        "mail_delete",
        "mail_mailbox_delete",
        "mail_draft_discard",
        "mail_draft_delete",
        "mail_settings",
        "whatsapp_call",
        "calendar_delete",
        "calendar_remove",
        "reminder_delete",
        "reminders_list_delete",
        "iwork_delete",
        "music_playlist_delete",
        "music_playlist_remove",
    }


SENDS = {
    "mail_send": (DraftTools, {"draft": 1, "subject": "Lab"}),
    "mail_redirect": (MessageTools, {"message_id": 1, "to": ["kim@example.com"]}),
    "safari_click": (SafariTools, {"selector": "a"}),
    "safari_submit": (SafariTools, {"selector": "form"}),
    "whatsapp_send": (WhatsAppTools, {"chat": "Kim", "message": "hi"}),
    "whatsapp_send_file": (WhatsAppTools, {"chat": "Kim", "path": __file__}),
}


def test_every_send_tool_is_walked_below():
    assert of_act(Act.SEND) == set(SENDS)


@pytest.mark.parametrize("name", SENDS)
async def test_a_send_answers_its_preview_and_a_code_before_anything_leaves(name):
    tool_set, args = SENDS[name]
    parameters = inspect.signature(tool_set).parameters
    given = {key: AsyncMock() for key in parameters}
    given["approval"] = SendApproval()
    for check in ("readable", "writable"):
        given[check] = lambda path: None
    tools = served(built(tool_set, **given))
    handler = next(t for t in tools if t.name == name).handler
    reply = await handler(args)
    assert reply["content"][0]["text"].startswith("Staged; nothing is sent yet.")


def test_every_switch_off_serves_no_tool():
    assert MacTools([]).tools() == []


def test_tools_hold_every_tool_of_every_set_in_order():
    hands = MacTools([FakeSet("calendar_events", "calendar_delete"), FakeSet("mail_send")])
    assert [definition.name for definition in hands.tools()] == [
        "calendar_events",
        "calendar_delete",
        "mail_send",
    ]


def test_each_call_builds_new_tool_objects():
    hands = MacTools([FakeSet("calendar_events")])
    assert hands.tools()[0] is not hands.tools()[0]


async def test_the_screen_set_serves_look_type_text_and_copy_text():
    typer = FakeTyper()
    tools = {
        definition.name: definition for definition in served(MacTools([screen(typer)]).tools())
    }
    assert list(tools) == ["look_at_screen", "type_text", "copy_text"]
    await tools["type_text"].handler({"text": "Dear Anna,"})
    await tools["copy_text"].handler({"text": "anna@example.com"})
    assert typer.pasted == ["Dear Anna,"]
    assert typer.copied == ["anna@example.com"]
