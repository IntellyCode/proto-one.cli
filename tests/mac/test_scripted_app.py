import asyncio

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.app_launcher import AppLauncher
from jarvis.mac.focus_keeper import FRONT, RAISE, FocusKeeper
from jarvis.mac.osa_error import OsaError
from jarvis.mac.scripted_app import ScriptedApp
from tests.mac.script_fake import ScriptedMac, ScriptedRunner

BUNDLE = "com.example.Player"
SCRIPT = "say hello"
MINE, OTHER = "501\tcom.apple.Safari", f"777\t{BUNDLE}"


def build(answer="done", running: str = "true") -> tuple[ScriptedApp, ScriptedMac]:
    """Returns an app over a Mac where it takes the front as `SCRIPT` runs."""
    mac = ScriptedMac()
    front = [MINE]

    async def run_script(*args: str) -> str:
        front[0] = OTHER
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def read_front(*args: str) -> str:
        return front[0]

    mac.rule(".running()", running)
    mac.rule("open -g", "")
    mac.rule(FRONT, read_front)
    mac.rule("unixId:parseInt", "ok")
    mac.rule(SCRIPT, run_script)
    runner = ScriptedRunner(mac)
    launcher = AppLauncher(runner, poll_s=0.0, deadline_s=0.01)
    return ScriptedApp("Player", BUNDLE, runner, launcher, FocusKeeper(runner)), mac


def restored(mac: ScriptedMac) -> list[tuple[str, ...]]:
    return mac.ran(RAISE)


async def test_an_answer_comes_back_and_the_front_returns():
    app, mac = build()
    assert await app.ask(SCRIPT, "a") == "done"
    assert mac.ran(SCRIPT) == [("a",)]
    assert restored(mac) == [("501",)]


async def test_a_closed_app_starts_hidden_and_one_that_stays_closed_is_still_starting():
    app, mac = build(running="false")
    with pytest.raises(AccessError) as error:
        await app.ask(SCRIPT)
    assert str(error.value) == "Player is still starting; the request can run again in a moment."
    assert ("open", "-g", "-j", "-b", BUNDLE) in mac.calls
    assert mac.ran(SCRIPT) == []


async def test_running_leaves_a_closed_app_closed():
    app, mac = build(running="false")
    assert await app.running() is False
    assert not [command for command in mac.calls if command[0] == "open"]


@pytest.mark.parametrize(
    ("thrown", "raised", "sentence"),
    [
        (
            "execution error: Not authorized. (-1743)",
            AccessError,
            "Automation of Player for Terminal is off; the owner turns it on in System "
            "Settings, Privacy & Security, Automation.",
        ),
        (
            "execution error: Error: JARVIS:No track 7 (live) is queued. (-2700)",
            ValueError,
            "No track 7 (live) is queued.",
        ),
        ("syntax error (-2741)", OsaError, "syntax error (-2741)"),
    ],
)
async def test_a_script_error_keeps_its_meaning_and_the_front_returns(thrown, raised, sentence):
    app, mac = build(OsaError(thrown))
    with pytest.raises(raised) as error:
        await app.ask(SCRIPT)
    assert str(error.value) == sentence
    assert restored(mac) == [("501",)]


@pytest.mark.parametrize(
    "stop", [TimeoutError("osascript ran past 15 s"), asyncio.CancelledError()]
)
async def test_the_front_returns_after_a_timeout_and_a_cancel(stop):
    app, mac = build(stop)
    with pytest.raises(type(stop)):
        await app.ask(SCRIPT)
    assert restored(mac) == [("501",)]


async def test_run_alone_leaves_the_front_to_the_script():
    app, mac = build()
    await app.run(SCRIPT)
    assert restored(mac) == []
