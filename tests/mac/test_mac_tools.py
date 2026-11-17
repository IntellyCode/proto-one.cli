from collections.abc import Awaitable, Callable
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from claude_agent_sdk import tool

from jarvis.config.automation_config import AutomationConfig
from jarvis.contracts import TaskRequest, WorkerTaskRecord
from jarvis.mac.calendar_tools import CalendarTools
from jarvis.mac.mac_tools import MacTools
from jarvis.mac.mail_tools import MailTools
from jarvis.mac.music_tools import MusicTools
from jarvis.mac.now_playing import NowPlaying
from jarvis.mac.reminders_tools import RemindersTools
from jarvis.mac.screen_tools import ScreenTools
from jarvis.mac.spotify_tools import SpotifyTools

ZONE = ZoneInfo("Europe/Berlin")

QUICK_NAMES = {
    "calendar_events",
    "calendar_calendars",
    "calendar_add",
    "reminders_open",
    "reminder_add",
    "reminder_done",
    "music_control",
    "music_now_playing",
    "spotify_control",
    "spotify_now_playing",
}
MAIL_TRIO = {"mail_unread", "mail_read", "mail_reply"}
_REFUSAL = "That act follows the owner's own request; this one came from another voice."
_PRIVATE = (
    "the owner's mail and calendar open at his own request; this one came from another voice."
)


def automation(**changes) -> AutomationConfig:
    """Returns the automation block of `config/jarvis.yaml` with `changes` applied."""
    values = {
        "chrome": False,
        "chrome_bundle": "com.google.Chrome",
        "chrome_ready_s": 20.0,
        "calendar": False,
        "eventkit_timeout_s": 10.0,
        "mail": False,
        "mail_model": "haiku",
        "mail_timeout_s": 480.0,
        "mail_guard": 40000,
        "mail_search_days": 90,
        "mail_search_box_s": 15.0,
        "music": False,
        "spotify": False,
        "safari": False,
        "books": False,
        "books_guard": 40000,
        "books_download_s": 120.0,
        "iwork": False,
        "iwork_guard": 40000,
        "iwork_timeout_s": 120.0,
        "screen": False,
        "screen_presence_s": 600.0,
        "osa_timeout_s": 15.0,
        "library_timeout_s": 60.0,
        "poll_s": 0.25,
        "approval_s": 600.0,
    }
    return AutomationConfig(**{**values, **changes})


def parse(text: str) -> float:
    """Returns the epoch time of a local ISO date-time."""
    return datetime.fromisoformat(text).replace(tzinfo=ZONE).timestamp()


def local(ts: float) -> datetime:
    """Returns `ts` in the test's zone."""
    return datetime.fromtimestamp(ts, ZONE)


def stage(readback: str, run: Callable[[], Awaitable[str]]) -> str:
    """Returns a fixed action id."""
    return "A-1"


async def owner() -> bool:
    return True


async def readable(path: str) -> str | None:
    """Returns None for a readable path."""
    return None


async def own_addresses() -> set[str]:
    """Returns the owner's mail addresses."""
    return {"denis@example.com"}


async def guest() -> bool:
    return False


async def present() -> str:
    return ""


async def away() -> str:
    return "the latest words in that conversation came from another voice"


def origin() -> tuple[str | None, str | None]:
    """Returns the conversation and turn ids of the turn being answered."""
    return "c1", "t1"


class FakeBook:
    """Stand-in for `ReminderBook` that records the calls a Reminders tool makes."""

    def __init__(self):
        self.added: list[str] = []
        self.completed: list[str] = []

    async def open(
        self, until_ts: float | None, list_name: str | None = None, account: str | None = None
    ) -> list:
        """Returns no reminders."""
        return []

    async def add(self, title: str, **options: Any):
        """Records the title."""
        self.added.append(title)

    async def complete(self, reminder_id: str):
        """Records the id."""
        self.completed.append(reminder_id)


class FakeFlags:
    """Stand-in for `ReminderFlags` that returns the flag it was given."""

    async def set(self, reminder_id: str, flagged: bool) -> bool:
        """Returns `flagged`."""
        return flagged


class FakeCalendarBook:
    """Stand-in for `CalendarBook` that records the calls a Calendar tool makes."""

    def __init__(self):
        self.added: list[str] = []

    async def events(
        self,
        start_ts: float,
        end_ts: float,
        calendar: str | None = None,
        account: str | None = None,
    ) -> list:
        """Returns no events."""
        return []

    async def add(self, title: str, start: str, **options: Any):
        """Records the title."""
        self.added.append(title)


class FakeMail:
    """Stand-in for `MailReader` that replays a body and records replies."""

    def __init__(
        self,
        body: str = "",
        error: Exception | None = None,
        subject: str | None = None,
    ):
        self._body = body
        self._error = error
        self._subject = subject
        self.search_days = 90
        self.search_box_s = 15.0
        self.read_ids: list[int] = []
        self.replies: list[tuple[int, str]] = []

    async def read(self, message_id: int, account: str = "", mailbox: str = "inbox") -> str:
        """Records the read and returns the body, or raises the scripted error."""
        self.read_ids.append(message_id)
        if self._error is not None:
            raise self._error
        return self._body

    async def reply(self, message_id: int, text: str) -> str | None:
        """Records the reply and returns the scripted window subject."""
        self.replies.append((message_id, text))
        return self._subject


class FakeEditor:
    """Stand-in for `MailEditor`."""


class FakeSender:
    """Stand-in for `MailSender`."""


class FakePlayer:
    """Stand-in for `PlayerRemote` that records actions and reports a playing track."""

    def __init__(self):
        self.actions: list[str] = []

    async def now(self, app: str) -> NowPlaying:
        """Returns a playing track."""
        return NowPlaying(
            app=app,
            state="playing",
            title="So What",
            artist="Miles Davis",
            album="Kind of Blue",
            position_s=65.0,
            duration_s=545.0,
        )

    async def act(self, app: str, action: str) -> NowPlaying:
        """Records the action and returns a playing track."""
        self.actions.append(action)
        return await self.now(app)


class FakeLibrary:
    """Stand-in for `MusicLibrary`."""


class FakeRemote:
    """Stand-in for `SpotifyRemote`."""


class FakePool:
    """Stand-in for the pool's `submit` that records requests and returns a task record."""

    def __init__(self, status: str = "queued", error: str | None = None):
        self.requests: list[TaskRequest] = []
        self._status = status
        self._error = error

    async def submit(self, request: TaskRequest) -> WorkerTaskRecord:
        """Records the request and returns it as a record with the scripted status."""
        self.requests.append(request)
        return WorkerTaskRecord(
            **request.model_dump(),
            status=self._status,
            started_ts=None,
            finished_ts=None,
            speech=None,
            detail=None,
            sources=[],
            cost_usd=None,
            error=self._error,
            injected_ids=[],
        )


def sets(player: FakePlayer, book: FakeBook, reader: FakeMail) -> list[Any]:
    """Builds one tool set per app over the fakes."""
    return [
        RemindersTools(book, FakeFlags(), stage, "the owner", parse, local),
        CalendarTools(FakeCalendarBook(), stage, "the owner", parse, local, own_addresses),
        MailTools(
            reader,
            FakeEditor(),
            FakeSender(),
            stage,
            "the owner",
            local,
            readable,
            readable,
            lambda: "task-1",
        ),
        MusicTools(player, FakeLibrary(), stage, "the owner"),
        SpotifyTools(player, FakeRemote()),
    ]


def hands(
    config: AutomationConfig | None = None,
    reader: FakeMail | None = None,
    player: FakePlayer | None = None,
    book: FakeBook | None = None,
) -> MacTools:
    """Builds `MacTools` over the fakes, with every app's set built."""
    reader = reader or FakeMail()
    return MacTools(
        config or automation(),
        "the owner",
        sets(player or FakePlayer(), book or FakeBook(), reader),
        reader,
    )


def every_area() -> MacTools:
    """Builds `MacTools` with every switch on over fresh fakes."""
    return hands(automation(calendar=True, mail=True, music=True, spotify=True))


class FakeTyper:
    """Stand-in for `TextTyper` that records the text each copy takes."""

    def __init__(self):
        self.texts: list[str] = []

    async def copy(self, text: str):
        """Records the text."""
        self.texts.append(text)


def screen_hands(
    typer: FakeTyper, absence: Callable[[], Awaitable[str]] = present
) -> MacTools:
    """Builds `MacTools` with the screen set beside the other apps' sets.

    `absence` is the screen set's task absence check.
    """
    screen = ScreenTools(
        SimpleNamespace(),
        SimpleNamespace(),
        typer,
        absence,
        "the owner",
    )
    return MacTools(
        automation(screen=True),
        "the owner",
        [*sets(FakePlayer(), FakeBook(), FakeMail()), screen],
        FakeMail(),
    )


async def test_every_switch_off_serves_no_tool():
    hands_off = MacTools(automation(), "the owner", [], None)
    assert hands_off.mind_tools(owner, FakePool().submit, origin) == []
    assert hands_off.worker_tools() == []


async def test_mind_tools_hold_the_quick_names_and_the_mail_trio():
    names = [
        definition.name
        for definition in every_area().mind_tools(owner, FakePool().submit, origin)
    ]
    assert set(names) == QUICK_NAMES | MAIL_TRIO
    assert len(names) == len(QUICK_NAMES | MAIL_TRIO)


@pytest.mark.parametrize(
    ("name", "args", "refusal"),
    [
        ("calendar_add", {"title": "Dentist", "start": "2026-11-15T09:00"}, _REFUSAL),
        ("reminder_add", {"title": "Call the garage"}, _REFUSAL),
        ("reminders_open", {}, _PRIVATE),
        ("calendar_events", {"from": "2026-11-15T00:00", "to": "2026-11-16T00:00"}, _PRIVATE),
        ("music_control", {"action": "pause"}, _REFUSAL),
        ("spotify_control", {"action": "next"}, _REFUSAL),
    ],
)
async def test_a_quick_tool_from_another_voice_is_refused(name, args, refusal):
    player, book = FakePlayer(), FakeBook()
    definitions = hands(
        automation(calendar=True, music=True, spotify=True),
        player=player,
        book=book,
    )
    quick = next(
        definition
        for definition in definitions.mind_tools(guest, FakePool().submit, origin)
        if definition.name == name
    )
    result = await quick.handler(args)
    assert result["content"][0]["text"] == refusal
    assert player.actions == []
    assert book.added == []


async def test_now_playing_serves_every_voice():
    definitions = every_area().mind_tools(guest, FakePool().submit, origin)
    music = next(definition for definition in definitions if definition.name == "music_now_playing")
    spotify = next(
        definition for definition in definitions if definition.name == "spotify_now_playing"
    )
    line = "So What by Miles Davis, from Kind of Blue: playing, 1:05 of 9:05."
    assert (await music.handler({}))["content"][0]["text"] == line
    assert (await spotify.handler({}))["content"][0]["text"] == line


async def test_a_mail_read_starts_a_background_task_and_returns_at_once():
    reader, pool = FakeMail(), FakePool()
    definitions = hands(automation(mail=True), reader=reader)
    starter = next(
        definition
        for definition in definitions.mind_tools(owner, pool.submit, origin)
        if definition.name == "mail_unread"
    )
    result = await starter.handler({"n": 5, "deliver": "on_ask"})
    request = pool.requests[0]
    assert request.effort == "low"
    assert request.model == "haiku"
    assert request.started_by == "quick"
    assert request.owner_started is True
    assert (request.conversation_id, request.origin_turn_id) == ("c1", "t1")
    assert request.deliver == "on_ask"
    assert request.task_id in result["content"][0]["text"]
    assert reader.read_ids == []


async def test_a_refused_mail_task_returns_the_stopped_line():
    pool = FakePool(status="failed", error="Mail is closed")
    definitions = hands(automation(mail=True))
    starter = next(
        definition
        for definition in definitions.mind_tools(owner, pool.submit, origin)
        if definition.name == "mail_read"
    )
    result = await starter.handler({"message_id": 7})
    assert result["content"][0]["text"] == (
        "The mail read stopped before it started: Mail is closed."
    )


async def test_a_confirmed_reply_names_its_window():
    reader = FakeMail(subject="Re: Plans")
    definitions = hands(automation(mail=True), reader=reader)
    reply = next(
        definition
        for definition in definitions.mind_tools(owner, FakePool().submit, origin)
        if definition.name == "mail_reply"
    )
    result = await reply.handler({"message_id": 7, "text": "I'll be there."})
    assert result["content"][0]["text"] == (
        "The reply window 'Re: Plans' is open in front in Mail with the owner's words above "
        "the quoted message; he reads it and sends it."
    )
    assert reader.replies == [(7, "I'll be there.")]


async def test_a_guest_gets_the_refusal_from_copy_text():
    typer = FakeTyper()
    definitions = screen_hands(typer)
    copy = next(
        definition
        for definition in definitions.mind_tools(guest, FakePool().submit, origin)
        if definition.name == "copy_text"
    )
    result = await copy.handler({"text": "Grüße"})
    assert result["content"][0]["text"] == _REFUSAL
    assert typer.texts == []


async def test_system_1_copies_on_its_own_check_while_the_task_presence_fails():
    typer = FakeTyper()
    definitions = screen_hands(typer, absence=away)
    copy = next(
        definition
        for definition in definitions.mind_tools(owner, FakePool().submit, origin)
        if definition.name == "copy_text"
    )
    result = await copy.handler({"text": "Grüße"})
    assert typer.texts == ["Grüße"]
    assert result["content"][0]["text"] == "On the clipboard: 5 characters."


def screen_set() -> SimpleNamespace:
    """Returns a stand-in tool set with the three screen tools and one reminder tool."""
    names = ("look_at_screen", "type_text", "copy_text", "reminder_add")

    async def answer(args: dict[str, Any]) -> dict[str, Any]:
        return {"content": []}

    return SimpleNamespace(
        tools=lambda: [tool(name, "Does.", {"type": "object"})(answer) for name in names]
    )


async def test_the_screen_tools_leave_the_worker_tools():
    definitions = MacTools(automation(), "the owner", [screen_set()], None)
    assert {definition.name for definition in definitions.worker_tools()} == {"reminder_add"}
    assert {definition.name for definition in definitions.screen_tools()} == {
        "look_at_screen",
        "type_text",
        "copy_text",
    }
    assert "copy_text" in {
        definition.name
        for definition in definitions.mind_tools(owner, FakePool().submit, origin)
    }
