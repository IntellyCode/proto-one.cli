# ruff: noqa: N802
import sqlite3
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.config.automation_config import AutomationConfig
from jarvis.mac.app import App
from jarvis.mac.apps import APPS
from jarvis.mac.books import books_library
from jarvis.mac.chrome.chrome_opener import ChromeOpener
from jarvis.mac.mac import Mac
from jarvis.machine.macos.permissions import MacPermissions
from jarvis.tools import Access, Act, Tool
from jarvis.tools.reply import EMPTY_SCHEMA
from tests.fakes.served import served
from tests.mac.test_books_tools import write_epub

QUEUE_FILE = Path("music_queue.json")


def automation(**changes) -> AutomationConfig:
    """Returns the automation block of `config/jarvis.yaml` with `changes` applied."""
    values = dict.fromkeys(AutomationConfig.model_fields, False)
    return AutomationConfig(**{**values, **changes})


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).timestamp()


def local(ts: float) -> datetime:
    """Returns `ts` as a local datetime."""
    return datetime.fromtimestamp(ts)


def readable(path: str) -> str | None:
    """Returns None for a readable path."""
    return None


class FakeStore:
    """Stand-in for `EventStore`."""


def make_mac(
    config: AutomationConfig,
    readable: Callable[[str], str | None] = readable,
    safe: bool = False,
) -> Mac:
    """Builds `Mac` over `config` with the album queue's name and file."""
    return Mac(
        config,
        "the owner",
        parse,
        local,
        queue_name="Jarvis queue",
        queue_file=QUEUE_FILE,
        readable=readable,
        writable=readable,
        chrome_env={},
        typer=object(),
        clipboard=object(),
        safe=safe,
    )


async def test_everything_off_builds_no_adapter_and_no_opener():
    mac = make_mac(automation())
    assert mac.chrome is None
    assert mac.tools() == []


async def test_calendar_on_builds_the_reminders_and_calendar_tools(monkeypatch):
    monkeypatch.setattr("jarvis.mac.event_store.EventStore", FakeStore)
    mac = make_mac(automation(calendar=True))
    names = {definition.name for definition in mac.tools()}
    assert {"reminders_open", "calendar_events"} <= names


async def test_mail_on_builds_the_reader_and_its_tools():
    mac = make_mac(automation(mail=True))
    names = {definition.name for definition in mac.tools()}
    assert "mail_send" in names


async def test_players_on_build_their_tools():
    mac = make_mac(automation(music=True, spotify=True))
    names = {definition.name for definition in mac.tools()}
    assert {"music_control", "spotify_control"} <= names


async def test_safari_on_builds_the_safari_tools():
    mac = make_mac(automation(safari=True))
    names = {definition.name for definition in mac.tools()}
    assert {"safari_tabs", "safari_click", "safari_bookmarks"} <= names


async def test_terminal_on_builds_the_terminal_tools():
    mac = make_mac(automation(terminal=True))
    names = {definition.name for definition in mac.tools()}
    assert names == {
        "terminal_run",
        "terminal_type",
        "terminal_read",
        "terminal_windows",
        "show_app",
    }


async def test_books_on_builds_the_books_tools():
    mac = make_mac(automation(books=True))
    names = {definition.name for definition in mac.tools()}
    assert names == {
        "books_search",
        "books_contents",
        "books_read",
        "books_highlights",
        "show_app",
    }


async def test_iwork_on_builds_the_iwork_tools():
    mac = make_mac(automation(iwork=True))
    names = {definition.name for definition in mac.tools()}
    assert names == {
        "iwork_documents",
        "iwork_read",
        "iwork_create",
        "iwork_save",
        "iwork_export",
        "iwork_close",
        "iwork_delete",
        "pages_edit",
        "keynote_edit",
        "numbers_edit",
        "show_app",
    }


async def test_a_worker_reads_a_book_within_its_read_rules_and_meets_their_refusal_outside(
    tmp_path: Path, monkeypatch
):
    books = tmp_path / "Books"
    write_epub(books / "In.epub")
    (tmp_path / "db").mkdir()
    with sqlite3.connect(tmp_path / "db" / "BKLibrary-1.sqlite") as db:
        db.execute(
            "CREATE TABLE ZBKLIBRARYASSET (Z_PK INTEGER, ZASSETID TEXT, ZTITLE TEXT, "
            "ZAUTHOR TEXT, ZCONTENTTYPE INTEGER, ZPATH TEXT, ZREADINGPROGRESS REAL, "
            "ZISFINISHED INTEGER, ZSTOREID TEXT, ZDATASOURCEIDENTIFIER TEXT, ZISHIDDEN INTEGER, "
            "ZLASTOPENDATE REAL)"
        )
        db.execute(
            "CREATE TABLE ZBKCOLLECTION (Z_PK INTEGER, ZTITLE TEXT, ZCOLLECTIONID TEXT, "
            "ZDELETEDFLAG INTEGER)"
        )
        db.execute("CREATE TABLE ZBKCOLLECTIONMEMBER (ZCOLLECTION INTEGER, ZASSET INTEGER)")
        db.executemany(
            "INSERT INTO ZBKLIBRARYASSET VALUES (?, ?, ?, '', 1, ?, 0, 0, NULL, '', 0, 0)",
            [(1, "IN", "Inside", str(books / "In.epub"))],
        )
    monkeypatch.setattr(books_library, "LIBRARY_DIR", tmp_path / "db")
    reply = {}
    for name, root in (("open", tmp_path), ("closed", tmp_path / "work")):
        rules = Access([root], [], [])
        mac = make_mac(automation(books=True), readable=rules.read_reason)
        tools = {item.name: item.handler for item in served(mac.tools())}
        result = await tools["books_read"]({"asset_id": "IN", "chapter": 0})
        reply[name] = result["content"][0]["text"]
    assert reply["open"].startswith("«Inside», chapter 0:\n\nx")
    assert "outside the readable folders" in reply["closed"]


async def test_chrome_on_builds_the_opener():
    mac = make_mac(automation(chrome=True))
    assert isinstance(mac.chrome, ChromeOpener)


def test_a_declared_app_is_served_with_its_line_permissions_and_window(monkeypatch, base_config):
    class Switches(AutomationConfig):
        chess: bool = False

    async def move(args: dict) -> str:
        return "e4"

    chess = App(
        switch="chess",
        line="Chess: move the pieces.",
        look_line="Chess: see the board.",
        tools=lambda context: [Tool("chess_move", "Moves.", EMPTY_SCHEMA, Act.CHANGE, move)],
        automation=("Chess",),
        windows={"Chess": "com.apple.Chess"},
    )
    for module in ("jarvis.mac.mac", "jarvis.machine.macos.permissions"):
        monkeypatch.setattr(f"{module}.APPS", (*APPS, chess))
    switches = Switches(**automation().model_dump(), chess=True)
    mac = make_mac(switches)
    move_tool, show = mac.tools()
    assert move_tool.name == "chess_move"
    assert show.input_schema()["properties"]["app"]["enum"] == ["Chess", "Notes"]
    assert mac.summary() == [
        "- Chess: move the pieces.",
        "- Any app: bring its window to the front.",
    ]
    assert make_mac(switches, safe=True).summary()[0] == "- Chess: see the board."
    config = base_config.model_copy(update={"automation": switches})
    assert MacPermissions(config).automation_apps() == ["Chess"]


class RecordingModule:
    """A stand-in module that records every attribute read."""

    def __init__(self, **attributes: Any):
        self._attributes = attributes
        self.reads: list[str] = []

    def __getattr__(self, name: str) -> Any:
        self.reads.append(name)
        if name in self._attributes:
            return self._attributes[name]
        raise AttributeError(name)


class FakeBoard:
    """A pasteboard stand-in that records the text it takes."""

    def __init__(self):
        self.texts: list[str] = []

    def clearContents(self) -> bool:
        """Returns True."""
        return True

    def setString_forType_(self, text: str, kind: str) -> bool:
        """Records the text and returns True."""
        self.texts.append(text)
        return True


def screen_modules(board: FakeBoard) -> tuple[RecordingModule, RecordingModule, RecordingModule]:
    """Returns the `ApplicationServices`, `Quartz` and `AppKit` stand-ins."""
    appkit = RecordingModule(
        NSPasteboard=RecordingModule(generalPasteboard=lambda: board),
        NSRunningApplication=RecordingModule(),
    )
    return RecordingModule(), RecordingModule(), appkit


def install_screen_modules(monkeypatch, board: FakeBoard) -> list[RecordingModule]:
    """Places the three stand-ins in `sys.modules` and returns them."""
    modules = list(screen_modules(board))
    for name, module in zip(("ApplicationServices", "Quartz", "AppKit"), modules, strict=True):
        monkeypatch.setitem(sys.modules, name, module)
    return modules


async def test_screen_on_builds_the_screen_tools(monkeypatch):
    board = FakeBoard()
    install_screen_modules(monkeypatch, board)
    mac = make_mac(automation(screen=True))
    names = {definition.name for definition in mac.tools()}
    assert names == {"look_at_screen", "type_text", "copy_text"}
    assert board.texts == []


async def test_whatsapp_adds_its_six_tools_when_on_and_none_when_off():
    on = make_mac(automation(whatsapp=True))
    names = {definition.name for definition in on.tools()}
    assert {name for name in names if name.startswith("whatsapp_")} == {
        "whatsapp_chats",
        "whatsapp_open",
        "whatsapp_scroll",
        "whatsapp_send",
        "whatsapp_send_file",
        "whatsapp_call",
    }
    assert make_mac(automation()).tools() == []


async def test_under_safe_an_apps_line_names_what_is_served(monkeypatch):
    monkeypatch.setattr("jarvis.mac.event_store.EventStore", FakeStore)
    config = automation(calendar=True, spotify=True, terminal=True)
    assert make_mac(config, safe=True).summary()[:4] == [
        "- Reminders: lists, open and completed reminders.",
        "- Calendar: calendars, events and their invitees.",
        "- Spotify: now playing.",
        "- Terminal: read a window, list the windows.",
    ]
    assert "add, edit" in make_mac(config).summary()[0]
