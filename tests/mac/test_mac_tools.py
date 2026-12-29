import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from jarvis.config.automation_config import AutomationConfig
from jarvis.mac.mail.draft_tools import DraftTools
from jarvis.mac.mail.message_tools import MessageTools
from jarvis.mac.safari.safari_tools import SafariTools
from jarvis.mac.screen.screen_tools import ScreenTools
from jarvis.mac.whatsapp.whatsapp_tools import WhatsAppTools
from jarvis.tools import Act, SendApproval, Tool
from tests.fakes.served import served
from tests.mac.test_mac import automation, make_mac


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


def mac_tools() -> list[Tool]:
    """Returns the tools of a `Mac` with every app on."""
    switches = dict.fromkeys(AutomationConfig.model_fields, True) | {"chrome": False}
    return make_mac(automation(**switches)).tools()


def built(tool_set, **given) -> list[Tool]:
    """Returns the tools of `tool_set` over stand-ins, with `given` in place of named ones."""
    parameters = inspect.signature(tool_set).parameters
    return tool_set(**{name: given.get(name, MagicMock()) for name in parameters}).tools()


def of_act(act: Act) -> set[str]:
    return {t.name for t in mac_tools() if t.act is act}


@pytest.fixture(autouse=True)
def event_store(monkeypatch):
    monkeypatch.setattr("jarvis.mac.event_store.EventStore", lambda: object())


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
    if tool_set is WhatsAppTools:
        given["app"], given["keeper"] = MagicMock(), MagicMock()
    if "messages" in given:
        given["messages"].find = lambda message_id, named: ("", "inbox")
    for check in ("readable", "writable"):
        given[check] = lambda path: None
    tools = served(built(tool_set, **given))
    handler = next(t for t in tools if t.name == name).handler
    reply = await handler(args)
    assert reply["content"][0]["text"].startswith("Staged; nothing is sent yet.")


async def test_each_call_builds_a_new_list():
    mac = make_mac(automation(terminal=True))
    assert mac.tools() is not mac.tools()


async def test_the_screen_set_serves_look_type_text_and_copy_text():
    typer = FakeTyper()
    tools = {
        definition.name: definition
        for definition in served(
            ScreenTools(SimpleNamespace(), SimpleNamespace(), typer, "the owner").tools()
        )
    }
    assert list(tools) == ["look_at_screen", "type_text", "copy_text"]
    await tools["type_text"].handler({"text": "Dear Anna,"})
    await tools["copy_text"].handler({"text": "anna@example.com"})
    assert typer.pasted == ["Dear Anna,"]
    assert typer.copied == ["anna@example.com"]
