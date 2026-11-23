import asyncio
import atexit
import os
import platform
import sys
import termios
from collections.abc import Awaitable, Callable, Iterator
from contextlib import ExitStack, contextmanager
from functools import partial
from pathlib import Path
from typing import Any, TextIO

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import TurnRecord, WorkerEvent
from jarvis.hotkeys import GlobalKeys
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.line_ui import LineUI
from jarvis.ui.status_line import StatusLine
from jarvis.ui.ui_sources import UiSources

TRUECOLOR_TERMS = frozenset({"truecolor", "24bit"})
RESET = "\x1b[?1000l\x1b[?1003l\x1b[?1015l\x1b[?1006l\x1b[?2004l\x1b[?1049l\x1b[?25h"


class TerminalUI:
    """The terminal: the brain view on a TTY in `plate` mode, the line UI otherwise.

    `run` returns when the user quits with Ctrl-D or Ctrl-C. The brain view stays on screen
    after that: `show_closing` turns it to its closing state while Jarvis shuts down, and
    `close` fades it into the background, then exits it, so the terminal leaves the alternate
    screen and mouse mode, then prints the one final line. While the brain view runs, its
    frames go to a duplicate of the terminal's stderr and file descriptor 2 points at
    `native_log`, so output that native libraries write to it lands in the log; `close` returns
    descriptor 2 to the terminal.
    `close` runs once. Its restoration runs whatever interrupts it, and at exit as the last
    resort: a brain view still running is cancelled and the terminal leaves its modes through
    `RESET`, the terminal mode saved at the start returns, and so does descriptor 2. The line
    UI runs with descriptor 2 on `native_log` too, returned to the terminal when its run ends
    on any path, and renders its status line from `sources`. `write` shows one clause of
    Jarvis's speech in the active UI. `mute`, set in voice mode, is the brain view's microphone
    mute. `message_worker`, set in the app, carries the owner's words from the worker view;
    `resume_worker` resumes an ended task on his request and `recent_workers` lists the tasks
    that ended since a time. The global keys of `config.global_keys` run in both UIs, started by
    `run` and ended by `close`; a helper that fails calls `report_failed(system, detail)` with the
    system `hotkeys`.
    """

    def __init__(
        self,
        bus: EventBus,
        config: UiConfig,
        sources: UiSources,
        native_log: Path,
        mute: Callable[[bool], Awaitable[None]] | None = None,
        message_worker: Callable[[str, str], Awaitable[str]] | None = None,
        resume_worker: Callable[[str], Awaitable[str]] | None = None,
        recent_workers: Callable[[float], Awaitable[list[WorkerEvent]]] | None = None,
        *,
        report_failed: Callable[[str, str], None],
    ) -> None:
        self._native_log = native_log
        self._keys = (
            GlobalKeys(
                bus,
                config.global_keys,
                native_log.parent / "hotkeys.log",
                partial(report_failed, "hotkeys"),
            )
            if config.global_keys is not None
            else None
        )
        self._stack = ExitStack()
        self._app_run: asyncio.Task[Any] | None = None
        self._tty_mode: list[Any] | None = None
        self._closed = False
        self._restored = False
        self._view: JarvisTui | LineUI
        if config.mode == "plate" and sys.stdout.isatty():
            self._view = JarvisTui(
                bus,
                config,
                sources,
                _color_system(config.color_system),
                mute,
                message_worker,
                resume_worker,
                recent_workers,
            )
        else:
            status = StatusLine()
            self._view = LineUI(
                bus,
                config,
                lambda: status.render(
                    sources.turn(),
                    sources.human(),
                    sources.running(),
                    sources.playing(),
                    sources.systems(),
                ),
                sources.turn,
            )

    def write(self, text: str) -> None:
        """Shows one clause of Jarvis's speech."""
        self._view.write(text)

    async def run(self) -> None:
        """Runs the active UI until the user quits; the brain view stays on screen after.

        The global keys run from the start of the UI until `close`.
        """
        if self._keys is not None:
            await self._keys.start()
        if isinstance(self._view, LineUI):
            with native_output(self._native_log):
                await self._view.run()
            return
        app = self._view
        if sys.__stdin__.isatty():
            self._tty_mode = termios.tcgetattr(sys.__stdin__.fileno())
        app.terminal = self._stack.enter_context(native_output(self._native_log))
        atexit.register(self._restore)
        self._app_run = asyncio.create_task(app.run_async())
        quit_requested = asyncio.create_task(app.quit_requested.wait())
        try:
            await asyncio.wait(
                [self._app_run, quit_requested], return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            quit_requested.cancel()

    async def wait_reload(self) -> None:
        """Returns when the user presses Ctrl-R in the brain view; under the line UI it waits on."""
        if isinstance(self._view, JarvisTui):
            await self._view.reload_requested.wait()
        else:
            await asyncio.Event().wait()

    def clear_reload(self) -> None:
        """Readies the brain view for the next Ctrl-R."""
        if isinstance(self._view, JarvisTui):
            self._view.reload_requested.clear()

    def show_history(self, records: list[TurnRecord]) -> None:
        """Shows the earlier turns of a resumed conversation."""
        self._view.show_history(records)

    def show_system(self, text: str) -> None:
        """Shows `text` as a system line."""
        if isinstance(self._view, JarvisTui):
            self._view.show_system(text)
        else:
            print(text)

    def show_closing(self) -> None:
        """Shows the brain view's closing state."""
        if isinstance(self._view, JarvisTui) and self._app_run is not None:
            self._view.quit_requested.clear()
            self._view.show_closing()

    async def close(self, line: str, fade: bool = True) -> None:
        """Exits the brain view, restores the terminal and prints `line`; later calls return.

        The brain view fades into the background first when `fade` holds.
        """
        if self._closed:
            return
        self._closed = True
        if self._keys is not None:
            await self._keys.close()
        try:
            if self._app_run is not None:
                if fade and not self._app_run.done():
                    await self._view.fade()
                self._view.exit()
                await asyncio.gather(self._app_run, return_exceptions=True)
                if not self._app_run.cancelled() and self._app_run.exception() is not None:
                    logger.opt(exception=self._app_run.exception()).error("Brain view failed")
        finally:
            self._restore()
        print(line)

    def _restore(self) -> None:
        if self._restored:
            return
        self._restored = True
        if self._app_run is not None and not self._app_run.done():
            self._app_run.cancel()
            self._view.terminal.write(RESET)
            self._view.terminal.flush()
        if self._tty_mode is not None:
            termios.tcsetattr(sys.__stdin__.fileno(), termios.TCSANOW, self._tty_mode)
        self._stack.close()


@contextmanager
def native_output(log: Path) -> Iterator[TextIO]:
    """Points file descriptor 2 at `log` and yields a stream on the former descriptor 2.

    Descriptor 2 returns to its former target when the block ends, on every path. A new log
    file is created with mode 0o600 and a new directory with 0o700.
    """
    log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    terminal = os.fdopen(os.dup(2), "w", encoding="utf-8")
    with open(log, "ab", opener=_private) as native:
        os.dup2(native.fileno(), 2)
    try:
        yield terminal
    finally:
        os.dup2(terminal.fileno(), 2)
        terminal.close()


def _private(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def _color_system(setting: str) -> str:
    if setting != "auto":
        return setting
    program = os.environ.get("TERM_PROGRAM")
    macos = int(platform.mac_ver()[0].split(".")[0] or 0)
    if (
        os.environ.get("COLORTERM") in TRUECOLOR_TERMS
        or program == "iTerm.app"
        or (program == "Apple_Terminal" and macos >= 26)
    ):
        return "truecolor"
    return "256"
