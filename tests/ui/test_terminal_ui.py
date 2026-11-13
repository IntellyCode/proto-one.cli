import asyncio
import os
import stat
import termios
import time
from functools import partialmethod
from pathlib import Path
from tty import setraw

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import Event, StopRequested, TurnView, UserTextSubmitted
from jarvis.ui import TerminalUI
from jarvis.ui import terminal_ui as module
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.line_ui import LineUI
from jarvis.ui.terminal_driver import TerminalDriver
from jarvis.ui.ui_sources import UiSources

PLATE = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
LOG = Path("unused-native.log")
IDLE = TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)


def sources() -> UiSources:
    return UiSources(
        turn=lambda: IDLE,
        human=lambda: None,
        running=lambda: [],
        clause=lambda: None,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: {},
    )


def tty(monkeypatch: pytest.MonkeyPatch, value: bool):
    monkeypatch.setattr(module.sys.stdout, "isatty", lambda: value)


async def started(ui: TerminalUI) -> None:
    """Returns once the brain view has started."""
    deadline = time.monotonic() + 10.0
    while ui._app_run is None or not ui._view.is_running:
        assert time.monotonic() < deadline, "the brain view did not start"
        await asyncio.sleep(0)


async def test_a_pipe_gets_the_line_ui_with_the_status_line_from_the_sources(monkeypatch):
    tty(monkeypatch, False)
    ui = TerminalUI(EventBus(asyncio.get_running_loop()), PLATE, sources(), LOG)
    assert isinstance(ui._view, LineUI)
    assert ui._view._status() == "● LISTENING | tasks: none"


async def test_a_terminal_gets_the_brain_view_in_plate_mode_and_lines_on_request(monkeypatch):
    tty(monkeypatch, True)
    bus = EventBus(asyncio.get_running_loop())
    assert isinstance(TerminalUI(bus, PLATE, sources(), LOG)._view, JarvisTui)
    lines = PLATE.model_copy(update={"mode": "lines"})
    assert isinstance(TerminalUI(bus, lines, sources(), LOG)._view, LineUI)


async def test_show_work_opens_the_work_page(monkeypatch):
    tty(monkeypatch, True)
    ui = TerminalUI(EventBus(asyncio.get_running_loop()), PLATE, sources(), LOG)
    calls: list[str] = []
    monkeypatch.setattr(ui._view, "show_view", calls.append)
    ui.show_work()
    assert calls == ["work"]


async def test_native_writes_land_in_the_log_while_frames_reach_the_terminal(tmp_path, capfd):
    log = tmp_path / "native.log"
    before = os.fstat(2).st_ino
    app = JarvisTui(EventBus(asyncio.get_running_loop()), PLATE, sources(), "truecolor")
    with module.native_output(log) as terminal:
        app.terminal = terminal
        assert TerminalDriver(app)._file is terminal
        async with app.run_test(size=(130, 42)) as pilot:
            await pilot.pause()
            screen = [app.plate.render_line(y).text for y in range(app.plate.size.height)]
            os.write(2, b"onnxruntime: warning\n")
            terminal.write("frame")
            terminal.flush()
            await pilot.pause()
            assert [app.plate.render_line(y).text for y in range(len(screen))] == screen
    assert os.fstat(2).st_ino == before
    assert log.read_bytes() == b"onnxruntime: warning\n"
    assert capfd.readouterr().err == "frame"


async def test_close_runs_once_and_restoration_is_safe_to_repeat(monkeypatch, tmp_path, capfd):
    tty(monkeypatch, True)
    headless = partialmethod(JarvisTui.run_async, headless=True, size=(130, 42))
    monkeypatch.setattr(JarvisTui, "run_async", headless)
    before = os.fstat(2).st_ino
    ui = TerminalUI(EventBus(asyncio.get_running_loop()), PLATE, sources(), tmp_path / "n.log")
    run = asyncio.create_task(ui.run())
    await started(ui)
    await ui._view.run_action("quit")
    await asyncio.wait_for(run, 2.0)
    await ui.close("Jarvis stopped.")
    await ui.close("Jarvis stopped.")
    ui._restore()
    assert os.fstat(2).st_ino == before
    assert capfd.readouterr() == ("Jarvis stopped.\n", "")


def settled(mode: list) -> list:
    """Returns a terminal mode without the kernel-managed PENDIN flag."""
    return [*mode[:3], mode[3] & ~termios.PENDIN, *mode[4:]]


async def test_a_cancelled_close_restores_fd_2_and_the_terminal_mode(monkeypatch, tmp_path):
    tty(monkeypatch, True)
    headless = partialmethod(JarvisTui.run_async, headless=True, size=(130, 42))
    monkeypatch.setattr(JarvisTui, "run_async", headless)
    master, slave = os.openpty()
    stdin = os.fdopen(slave, "r")
    monkeypatch.setattr(module.sys, "__stdin__", stdin)
    mode = termios.tcgetattr(slave)
    before = os.fstat(2).st_ino
    try:
        ui = TerminalUI(EventBus(asyncio.get_running_loop()), PLATE, sources(), tmp_path / "n.log")
        run = asyncio.create_task(ui.run())
        await started(ui)
        setraw(slave)
        closing = asyncio.create_task(ui.close("Jarvis stopped."))
        await asyncio.sleep(0)
        closing.cancel()
        await asyncio.gather(run, closing, return_exceptions=True)
        assert os.fstat(2).st_ino == before
        assert settled(termios.tcgetattr(slave)) == settled(mode)
        assert ui._app_run is not None and ui._app_run.done()
    finally:
        stdin.close()
        os.close(master)


def test_fd_2_returns_when_the_run_raises(tmp_path):
    before = os.fstat(2).st_ino
    with pytest.raises(RuntimeError), module.native_output(tmp_path / "native.log"):
        assert os.fstat(2).st_ino != before
        raise RuntimeError
    assert os.fstat(2).st_ino == before


def test_a_new_native_log_and_its_directory_are_private(tmp_path):
    log = tmp_path / "logs" / "native.log"
    with module.native_output(log):
        pass
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    assert stat.S_IMODE(log.parent.stat().st_mode) == 0o700


async def test_the_pipe_fallback_publishes_typed_lines_and_stops(monkeypatch, tmp_path):
    tty(monkeypatch, False)
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(Event)
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        run = asyncio.create_task(TerminalUI(bus, PLATE, sources(), tmp_path / "native.log").run())
        pipe.send_text("hello\r\r\x04")
        await asyncio.wait_for(run, 2.0)
    subscription.close()
    events = [event async for event in subscription]
    assert [type(event) for event in events] == [UserTextSubmitted, StopRequested]


async def test_the_line_ui_sends_native_writes_to_the_log_and_restores_fd_2(
    monkeypatch, tmp_path
):
    tty(monkeypatch, False)
    log = tmp_path / "logs" / "native.log"
    before = os.fstat(2).st_ino
    during: list[int] = []

    async def run(self):
        during.append(os.fstat(2).st_ino)
        os.write(2, b"onnxruntime: warning\n")

    monkeypatch.setattr(LineUI, "run", run)
    await TerminalUI(EventBus(asyncio.get_running_loop()), PLATE, sources(), log).run()
    assert during == [log.stat().st_ino]
    assert os.fstat(2).st_ino == before
    assert log.read_bytes() == b"onnxruntime: warning\n"


async def test_the_line_ui_restores_fd_2_when_its_run_raises(monkeypatch, tmp_path):
    tty(monkeypatch, False)
    before = os.fstat(2).st_ino

    async def run(self):
        raise RuntimeError("line UI failed")

    monkeypatch.setattr(LineUI, "run", run)
    ui = TerminalUI(EventBus(asyncio.get_running_loop()), PLATE, sources(), tmp_path / "n.log")
    with pytest.raises(RuntimeError, match="line UI failed"):
        await ui.run()
    assert os.fstat(2).st_ino == before


@pytest.mark.parametrize(
    ("environ", "mac", "expected"),
    [
        ({"COLORTERM": "truecolor"}, "15.0", "truecolor"),
        ({"TERM_PROGRAM": "iTerm.app"}, "15.0", "truecolor"),
        ({"TERM_PROGRAM": "Apple_Terminal"}, "26.6.2", "truecolor"),
        ({"TERM_PROGRAM": "Apple_Terminal"}, "15.6", "256"),
        ({}, "26.6.2", "256"),
    ],
)
def test_auto_colour_follows_the_terminal(monkeypatch, environ, mac, expected):
    for name in ("COLORTERM", "TERM_PROGRAM"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(module.platform, "mac_ver", lambda: (mac, ("", "", ""), ""))
    assert module._color_system("auto") == expected
    assert module._color_system("256") == "256"
