"""One WhatsApp act works the window at a time, and one that ran out of time is told honestly.

The real driver works the fake window of `whatsapp_fakes`, through the tools as served.
"""

import asyncio
import threading
from typing import Any

import pytest

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.whatsapp import whatsapp_app
from jarvis.mac.whatsapp.whatsapp_app import WhatsAppApp
from jarvis.mac.whatsapp.whatsapp_tools import WhatsAppTools
from jarvis.tools import SendApproval, Toolset
from tests.mac.whatsapp_fakes import World

LIMIT_S = 0.3
TERMINAL = (501, "com.apple.Terminal")


@pytest.fixture(autouse=True)
def quiet_window(monkeypatch):
    monkeypatch.setattr(whatsapp_app, "WAIT_S", 0.05)
    monkeypatch.setattr(whatsapp_app.subprocess, "run", lambda command, **options: None)


class Front(FocusKeeper):
    """A front that stays the Terminal's."""

    def __init__(self):
        super().__init__(None)

    async def front(self) -> tuple[int, str]:
        """Answers the Terminal."""
        return TERMINAL

    async def restore(self, before, bundle: str) -> bool:
        """Reports the front given back."""
        return True


class Hold:
    """Stops the driver's thread at one step of the window until `go` is set."""

    def __init__(self, step):
        self.reached, self.go, self._step = threading.Event(), threading.Event(), step

    def __call__(self, *args):
        """Waits for `go`, then runs the step."""
        self.reached.set()
        self.go.wait(5)
        return self._step(*args)


def served(world: World, readable=lambda path: None) -> dict[str, Any]:
    driver = WhatsAppApp(world.ax, world.apps, world.quartz, world.clipboard, 0.001, 10.0)
    tools = WhatsAppTools(driver, Front(), SendApproval(), readable).tools()
    return {tool.name: tool.handler for tool in Toolset(tools, LIMIT_S).wrapped}


async def say(handler, args: dict) -> str:
    return (await handler(args))["content"][0]["text"]


async def staged(handler, args: dict) -> dict:
    code = (await say(handler, args)).split("Code: ")[1][:6]
    return {**args, "confirm": code}


async def free(handlers: dict) -> str:
    """Returns once the window is free again, through one more act."""
    return await say(handlers["whatsapp_chats"], {})


MESSAGE = {"chat": "Anna", "message": "Hi"}


async def test_a_send_that_ran_out_of_time_at_its_press_is_told_as_possibly_sent():
    world = World()
    hold = world._send = Hold(world._send)
    handlers = served(world)
    reply = await say(handlers["whatsapp_send"], await staged(handlers["whatsapp_send"], MESSAGE))
    hold.go.set()
    await free(handlers)
    assert "may have gone out" in reply and "Read the chat" in reply
    assert world.sent == ["Hi"]


async def test_a_send_that_ran_out_of_time_before_its_press_never_presses_it():
    world = World()
    hold = world.mangle = Hold(world.mangle)
    handlers = served(world)
    reply = await say(handlers["whatsapp_send"], await staged(handlers["whatsapp_send"], MESSAGE))
    hold.go.set()
    await free(handlers)
    assert "Nothing was sent" in reply
    assert world.sent == []


async def test_a_file_send_that_ran_out_of_time_before_its_press_never_presses_it(tmp_path):
    path = tmp_path / "offer.pdf"
    path.write_text("x")
    world = World(files=(str(path.resolve()),))
    hold = world._preview = Hold(world._preview)
    handlers = served(world)
    args = {"chat": "Anna", "path": str(path)}
    confirmed = await staged(handlers["whatsapp_send_file"], args)
    reply = await say(handlers["whatsapp_send_file"], confirmed)
    hold.go.set()
    await free(handlers)
    assert "Nothing was sent" in reply
    assert world.sent_files == []


async def test_a_call_that_waits_says_so_and_leaves_the_window_to_the_act_in_it():
    world = World()
    hold = world.open_chat = Hold(world.open_chat)
    handlers = served(world)
    first = await say(handlers["whatsapp_open"], {"chat": "Anna"})
    assert hold.reached.is_set() and "Nothing was sent" in first
    second = await say(handlers["whatsapp_open"], {"chat": "Family"})
    assert second == "Another WhatsApp act still holds the window; this call did nothing."
    assert world.log == []
    hold.go.set()
    await free(handlers)
    assert "open Family" not in world.log


async def test_an_act_cancelled_from_outside_stops_before_its_next_step():
    world = World()
    hold = world.mangle = Hold(world.mangle)
    handlers = served(world)
    call = asyncio.create_task(
        say(handlers["whatsapp_send"], await staged(handlers["whatsapp_send"], MESSAGE))
    )
    await asyncio.to_thread(hold.reached.wait, 5)
    call.cancel()
    await asyncio.gather(call, return_exceptions=True)
    hold.go.set()
    await free(handlers)
    assert world.sent == []


async def test_a_code_sends_only_the_file_previewed(tmp_path):
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "offer.pdf").write_text(folder)
    world = World(files=tuple(str((tmp_path / f / "offer.pdf").resolve()) for f in "ab"))
    handlers = served(world)
    args = {"chat": "Anna", "path": str(tmp_path / "a/offer.pdf")}
    confirmed = await staged(handlers["whatsapp_send_file"], args)
    reply = await say(
        handlers["whatsapp_send_file"], {**confirmed, "path": str(tmp_path / "b/offer.pdf")}
    )
    assert "differs" in reply and world.sent_files == []
