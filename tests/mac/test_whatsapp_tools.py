# ruff: noqa: D102
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from jarvis.mac.whatsapp.whatsapp_tools import WhatsAppTools
from jarvis.tools.reply import text
from jarvis.tools.send_approval import SendApproval
from tests.fakes.served import served

BUBBLE = "Your message, Hi, 13:52, Sent to Anna, Sent"


class FakeApp:
    """Stand-in for `WhatsAppApp` that records its calls."""

    def __init__(self, call_available: bool = True, ambiguous: bool = False):
        self.calls: list[tuple] = []
        self._available = call_available
        self._ambiguous = ambiguous

    def chats(self) -> list[str]:
        self.calls.append(("chats",))
        return ["Anna", "Family"]

    def search(self, query: str) -> list[str]:
        self.calls.append(("search", query))
        return ["Anna Lee"]

    def open(self, name: str) -> str:
        self.calls.append(("open", name))
        if self._ambiguous:
            raise ValueError(f"No chat is named {name}; candidates: Anna, Anna Lee.")
        return name

    def draft(self) -> str:
        return "half a thought"

    def messages(self, n: int) -> list[str]:
        return [BUBBLE]

    def scroll_chats(self, direction: str, pages: int) -> list[str]:
        self.calls.append(("scroll_chats", direction, pages))
        return ["Zoe"]

    def scroll_messages(self, direction: str, pages: int) -> list[str]:
        self.calls.append(("scroll_messages", direction, pages))
        return [BUBBLE]

    def send_message(self, name: str, text: str) -> str:
        self.calls.append(("send_message", name, text))
        return BUBBLE

    def send_file(self, name: str, path: str, kind: str, caption: str) -> str:
        self.calls.append(("send_file", name, path, kind, caption))
        return "Your message, a file"

    def call_available(self, kind: str) -> bool:
        return self._available

    def call(self, name: str, kind: str) -> str:
        self.calls.append(("call", name, kind))
        return f"Started a WhatsApp {kind} call with {name}."


class FakeKeeper:
    """Stand-in for `FocusKeeper` that records the restores."""

    def __init__(self):
        self.restores: list[tuple[tuple[int, str] | None, str]] = []

    async def front(self) -> tuple[int, str] | None:
        return (501, "com.apple.Terminal")

    async def restore(self, before: tuple[int, str] | None, app_bundle: str) -> bool:
        self.restores.append((before, app_bundle))
        return True


class Gate:
    """Stand-in for the approval gate's `stage` that keeps each readback and run."""

    def __init__(self):
        self.staged: list[tuple[str, Callable[[], Awaitable[str]]]] = []

    async def send(
        self, tool: str, args: dict[str, Any], preview: str, run: Callable[[], Awaitable[str]]
    ) -> dict[str, Any]:
        self.staged.append((preview, run))
        return text(f"Staged as A-{len(self.staged)}")


def readable(path: str) -> str | None:
    return "the path lies outside the read folders" if path.startswith("/secret") else None


def build(app: FakeApp, gate: Gate, keeper: FakeKeeper | None = None) -> WhatsAppTools:
    return WhatsAppTools(app, keeper or FakeKeeper(), gate, readable)


async def call(hands: WhatsAppTools, name: str, args: dict) -> str:
    definition = next(item for item in served(hands.tools()) if item.name == name)
    return (await definition.handler(args))["content"][0]["text"]


async def test_the_set_holds_the_six_tools():
    names = {item.name for item in build(FakeApp(), Gate()).tools()}
    assert names == {
        "whatsapp_chats",
        "whatsapp_open",
        "whatsapp_scroll",
        "whatsapp_send",
        "whatsapp_send_file",
        "whatsapp_call",
    }


async def test_chats_list_the_visible_names_or_the_search_results():
    app = FakeApp()
    hands = build(app, Gate())
    assert await call(hands, "whatsapp_chats", {}) == "Anna\nFamily"
    assert await call(hands, "whatsapp_chats", {"query": "ann"}) == "Anna Lee"
    assert app.calls == [("chats",), ("search", "ann")]


async def test_open_answers_header_draft_and_recent_messages_and_gives_the_front_back():
    keeper = FakeKeeper()
    reply = await call(build(FakeApp(), Gate(), keeper), "whatsapp_open", {"chat": "Anna"})
    assert "Open chat: Anna" in reply and "half a thought" in reply and BUBBLE in reply
    assert keeper.restores == [((501, "com.apple.Terminal"), "net.whatsapp.WhatsApp")]


async def test_scroll_runs_at_once_on_the_named_area():
    app = FakeApp()
    hands = build(app, Gate())
    assert await call(hands, "whatsapp_scroll", {"area": "chats", "direction": "down"}) == "Zoe"
    await call(hands, "whatsapp_scroll", {"area": "messages", "direction": "up", "pages": 3})
    assert app.calls == [("scroll_chats", "down", 1), ("scroll_messages", "up", 3)]


async def test_send_stages_the_readback_and_sends_only_after_the_yes():
    app, gate = FakeApp(), Gate()
    reply = await call(build(app, gate), "whatsapp_send", {"chat": "Anna", "message": "Hi\nthere"})
    assert reply.startswith("Staged as A-1")
    readback, run = gate.staged[0]
    assert readback == "Send WhatsApp message to Anna: «Hi\nthere»"
    assert ("send_message", "Anna", "Hi\nthere") not in app.calls
    assert await run() == f"Sent to Anna: {BUBBLE}"
    assert ("send_message", "Anna", "Hi\nthere") in app.calls


async def test_an_ambiguous_chat_name_answers_the_candidates_and_stages_nothing():
    gate = Gate()
    reply = await call(
        build(FakeApp(ambiguous=True), gate), "whatsapp_send", {"chat": "Ann", "message": "Hi"}
    )
    assert "candidates: Anna, Anna Lee" in reply and gate.staged == []


async def test_send_file_stages_with_the_file_name_and_caption(tmp_path: Path):
    path = tmp_path / "report.pdf"
    path.write_text("x")
    app, gate = FakeApp(), Gate()
    await call(
        build(app, gate),
        "whatsapp_send_file",
        {"chat": "Anna", "path": str(path), "kind": "photo", "caption": "the report"},
    )
    readback, run = gate.staged[0]
    assert readback == "Send WhatsApp photo report.pdf to Anna with caption «the report»"
    assert not any(call[0] == "send_file" for call in app.calls)
    await run()
    assert ("send_file", "Anna", str(path.resolve()), "photo", "the report") in app.calls


async def test_send_file_rejects_an_unreadable_relative_or_missing_path(tmp_path: Path):
    gate = Gate()
    hands = build(FakeApp(), gate)
    for path in ("/secret/key.pem", "relative.txt", str(tmp_path / "missing.txt")):
        reply = await call(hands, "whatsapp_send_file", {"chat": "Anna", "path": path})
        assert not reply.startswith("Staged")
    assert gate.staged == []


async def test_a_call_the_chat_does_not_offer_answers_without_staging():
    gate = Gate()
    reply = await call(
        build(FakeApp(call_available=False), gate),
        "whatsapp_call",
        {"chat": "Family", "kind": "voice"},
    )
    assert reply == "WhatsApp offers no voice call in Family."
    assert gate.staged == []


async def test_a_call_starts_at_once():
    app, gate = FakeApp(), Gate()
    await call(build(app, gate), "whatsapp_call", {"chat": "Anna", "kind": "video"})
    assert ("call", "Anna", "video") in app.calls
    assert gate.staged == []


async def test_the_real_approval_stages_without_a_code_and_sends_once_with_it():
    app = FakeApp()
    hands = WhatsAppTools(app, FakeKeeper(), SendApproval(), readable)
    args = {"chat": "Anna", "message": "Hi"}
    staged = await call(hands, "whatsapp_send", args)
    assert "Send WhatsApp message to Anna: «Hi»" in staged
    assert ("send_message", "Anna", "Hi") not in app.calls
    code = staged.split("Code: ")[1].split(",")[0]
    sent = await call(hands, "whatsapp_send", {**args, "confirm": code})
    again = await call(hands, "whatsapp_send", {**args, "confirm": code})
    assert sent == f"Sent to Anna: {BUBBLE}" and "unknown or already used" in again
    assert app.calls.count(("send_message", "Anna", "Hi")) == 1


async def test_a_message_changed_after_staging_refuses():
    hands = WhatsAppTools(FakeApp(), FakeKeeper(), SendApproval(), readable)
    staged = await call(hands, "whatsapp_send", {"chat": "Anna", "message": "Hi"})
    code = staged.split("Code: ")[1].split(",")[0]
    reply = await call(hands, "whatsapp_send", {"chat": "Anna", "message": "Bye", "confirm": code})
    assert "differs" in reply
