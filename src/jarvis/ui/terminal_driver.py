from typing import TYPE_CHECKING

from textual.drivers.linux_driver import LinuxDriver

if TYPE_CHECKING:
    from jarvis.ui.jarvis_tui import JarvisTui


class TerminalDriver(LinuxDriver):
    """Textual's terminal driver writing every frame to `app.terminal`.

    `LinuxDriver` is Textual's driver for POSIX terminals, macOS's included.
    """

    def __init__(
        self,
        app: "JarvisTui",
        *,
        debug: bool = False,
        mouse: bool = True,
        size: tuple[int, int] | None = None,
    ) -> None:
        super().__init__(app, debug=debug, mouse=mouse, size=size)
        self._file = app.terminal
