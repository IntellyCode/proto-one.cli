import asyncio
import os
import stat
from pathlib import Path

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
IDLE = TurnView(state="idle")


def sources() -> UiSources:
    return UiSources(
        turn=lambda: IDLE,
        human=lambda: None,
        running=lambda: [],
        clause=lambda: None,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: {},
        feed=lambda task_id: [],
        feed_size=500,
    )


def tty(monkeypatch: pytest.MonkeyPatch, value: bool):
    monkeypatch.setattr(module.sys.stdout, "isatty", lambda: value)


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




async def test_wait_quit_returns_for_a_press_made_after_the_closing_state_began(monkeypatch):
    tty(monkeypatch, True)
    ui = TerminalUI(EventBus(asyncio.get_running_loop()), PLATE, sources(), LOG)
    ui._app_run = asyncio.get_running_loop().create_future()
    monkeypatch.setattr(ui._view, "show_closing", lambda: None)
    ui._view.quit_requested.set()
    ui.show_closing()
    waiting = asyncio.create_task(ui.wait_quit())
    await asyncio.sleep(0)
    assert not waiting.done()
    waiting.cancel()
    await asyncio.gather(waiting, return_exceptions=True)
    ui._view.quit_requested.set()
    await asyncio.wait_for(ui.wait_quit(), 1.0)
