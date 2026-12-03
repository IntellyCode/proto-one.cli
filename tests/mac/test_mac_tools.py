import inspect
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from claude_agent_sdk import tool

from jarvis.mac.app_front_tools import AppFrontTools
from jarvis.mac.books_tools import BooksTools
from jarvis.mac.calendar_tools import CalendarTools
from jarvis.mac.iwork_tools import IWorkTools
from jarvis.mac.mac_tools import MacTools
from jarvis.mac.mail_settings_tools import MailSettingsTools
from jarvis.mac.mail_tools import MailTools
from jarvis.mac.music_tools import MusicTools
from jarvis.mac.reminders_tools import RemindersTools
from jarvis.mac.safari_tools import SafariTools
from jarvis.mac.screen_tools import ScreenTools
from jarvis.mac.spotify_tools import SpotifyTools
from jarvis.mac.terminal_tools import TerminalTools
from jarvis.mac.whatsapp_tools import WhatsAppTools
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text


async def present() -> str:
    return ""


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

    def __init__(self, *names: str, summary: str = "", judged: tuple[str, ...] = ()):
        self._names = names
        self.SUMMARY = summary
        self.JUDGED = frozenset(judged)

    def tools(self) -> list[Any]:
        """Returns a fresh tool per name."""
        return [tool(name, name, EMPTY_SCHEMA)(_answer(name)) for name in self._names]


def _answer(name: str) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    async def run(args: dict[str, Any]) -> dict[str, Any]:
        return text(name)

    return run


def screen(typer: FakeTyper) -> ScreenTools:
    return ScreenTools(SimpleNamespace(), SimpleNamespace(), typer, present, "the owner")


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
    MailSettingsTools,
    MailTools,
    MusicTools,
    RemindersTools,
    SafariTools,
    ScreenTools,
    SpotifyTools,
    TerminalTools,
    WhatsAppTools,
]


@pytest.mark.parametrize("tool_set", TOOL_SETS)
def test_every_tool_set_carries_a_summary_string(tool_set):
    assert isinstance(tool_set.SUMMARY, str)


@pytest.mark.parametrize("tool_set", TOOL_SETS)
def test_every_judged_name_is_a_tool_of_its_set(tool_set):
    parameters = inspect.signature(tool_set).parameters
    hands = tool_set(**{name: MagicMock() for name in parameters})
    served = {definition.name for definition in hands.tools()}
    assert tool_set.JUDGED <= served


def test_the_judged_tools_are_the_deletes_the_sends_the_calls_and_the_code_runners():
    judged = frozenset().union(*(tool_set.JUDGED for tool_set in TOOL_SETS))
    assert judged == {
        "terminal_run",
        "terminal_type",
        "safari_js",
        "safari_click",
        "safari_submit",
        "mail_send",
        "mail_redirect",
        "mail_delete",
        "mail_mailbox_delete",
        "mail_draft_discard",
        "mail_draft_delete",
        "mail_settings",
        "whatsapp_send",
        "whatsapp_send_file",
        "whatsapp_call",
        "calendar_delete",
        "calendar_remove",
        "reminder_delete",
        "reminders_list_delete",
        "iwork_delete",
        "music_playlist_delete",
        "music_playlist_remove",
    }


def test_judged_is_the_union_of_the_judged_names_of_the_sets():
    hands = MacTools(
        [FakeSet("a", "b", judged=("b",)), FakeSet("c", judged=("c",)), FakeSet("d")]
    )
    assert hands.judged() == {"b", "c"}
    assert MacTools([]).judged() == frozenset()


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


async def test_the_screen_set_serves_look_and_the_quick_type_and_copy():
    typer = FakeTyper()
    tools = {definition.name: definition for definition in MacTools([screen(typer)]).tools()}
    assert list(tools) == ["look_at_screen", "type_text", "copy_text"]
    await tools["type_text"].handler({"text": "Dear Anna,"})
    await tools["copy_text"].handler({"text": "anna@example.com"})
    assert typer.pasted == ["Dear Anna,"]
    assert typer.copied == ["anna@example.com"]
