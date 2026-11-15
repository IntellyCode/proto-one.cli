import contextlib
import json
import os
import select
import signal
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

from AppKit import (
    NSURL,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSEvent,
    NSFloatingWindowLevel,
    NSMakeRect,
    NSMakeSize,
    NSPointInRect,
    NSScreen,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskNonactivatingPanel,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
    NSWindowStyleMaskUtilityWindow,
)
from PyObjCTools import AppHelper
from WebKit import WKContentRuleListStore

from jarvis.panel.floating_panel import FloatingPanel
from jarvis.panel.panel_command import PanelCommand
from jarvis.panel.panel_content import PanelContent
from jarvis.panel.panel_event import PanelEvent
from jarvis.panel.panel_geometry import (
    MIN_HEIGHT,
    MIN_WIDTH,
    clamp_frame,
    fit_frame,
    free_slot,
    panel_frame,
    rect_tuple,
)

BLOCK_RULES = json.dumps(
    [
        {"trigger": {"url-filter": pattern}, "action": {"type": "block"}}
        for pattern in ("^https?://", "^wss?://", "^ftp://")
    ]
)
QUIT_GRACE_S = 3.0
LOG_CHARS = 200
MASK = (
    NSWindowStyleMaskTitled
    | NSWindowStyleMaskClosable
    | NSWindowStyleMaskResizable
    | NSWindowStyleMaskUtilityWindow
    | NSWindowStyleMaskNonactivatingPanel
)
BEHAVIOUR = (
    NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary
)


class PanelHost:
    """The panel helper: one floating panel per task, driven by JSON lines.

    `read` takes command lines from a stream on a background thread and hands each to the main
    thread; `handle` answers every command with one event on `out`. A panel is a non-activating
    `FloatingPanel` at the floating level that joins every Space and full-screen apps, ordered
    front with `orderFrontRegardless`, so the owner's front app keeps its focus; a click makes it
    key for Esc and the page's keys. A new panel opens in the content rectangle its `show`
    carries, fitted onto the screens with `clamp_frame`, or near the top right of the screen under
    the mouse pointer in the lowest free cascade slot, covering `area` of that screen's visible
    area at `ratio`. Its content takes a minimum size of `MIN_WIDTH` by `MIN_HEIGHT`, and pages
    and pictures scale with the window. A picture panel takes the picture's aspect ratio at the
    show that creates it with an empty frame and at each show whose file carries a new
    `(st_mtime_ns, st_size)` stamp; a panel created from a stored frame keeps that frame, and an
    in-page navigation keeps the size the panel holds. A `show` that orders a panel front answers
    `shown` for a panel that is visible after the order front, and answers `no_display` and
    drops the panel when it stays hidden; a redraw of a panel on screen answers `shown`. A rule
    list that fails to compile makes every `web` show answer a `load:` error; pictures and models
    show. A panel created for a show whose view fails to build leaves the helper with the failure.
    `release` and
    the owner's close drop a panel's view and its page and report its content rectangle in a
    `hidden` or a `closed` event. The end of the input stream or of the parent process quits the
    helper, and the process ends `QUIT_GRACE_S` later even when its run loop is stalled. The
    content-rule store lives in the folder `start` receives.
    """

    def __init__(self, out: TextIO, ratio: float, area: float):
        self._out = out
        self._ratio = ratio
        self._area = area
        self._panels: dict[str, FloatingPanel] = {}
        self._content: PanelContent | None = None
        self._rules_error = ""

    def start(self, rules_dir: str):
        """Compiles the content rule list every panel web view carries.

        Args:
            rules_dir: The folder of the content-rule store; it is created when absent.
        """
        Path(rules_dir).mkdir(parents=True, exist_ok=True)
        store = WKContentRuleListStore.storeWithURL_(
            NSURL.fileURLWithPath_isDirectory_(rules_dir, True)
        )
        store.compileContentRuleListForIdentifier_encodedContentRuleList_completionHandler_(
            "jarvis-panel-local", BLOCK_RULES, self._compiled
        )

    def read(self, stream: TextIO):
        """Reads command lines from `stream`.

        Hands each line to the main thread and leaves at the end of the stream.
        """
        for line in stream:
            AppHelper.callAfter(self.handle, line)
        self.leave()

    def watch(self, parent: int):
        """Waits for the process `parent` to end, then leaves.

        A parent already gone leaves at once.
        """
        queue = select.kqueue()
        event = select.kevent(
            parent,
            filter=select.KQ_FILTER_PROC,
            flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
            fflags=select.KQ_NOTE_EXIT,
        )
        with contextlib.suppress(ProcessLookupError):
            queue.control([event], 1, None)
        self.leave()

    def leave(self):
        """Quits through the run loop and ends the process `QUIT_GRACE_S` later in any case."""
        AppHelper.callAfter(self.quit_app)
        timer = threading.Timer(QUIT_GRACE_S, os._exit, (0,))
        timer.daemon = True
        timer.start()

    def handle(self, line: str):
        """Answers one command line with one event."""
        command = PanelCommand.model_validate_json(line)
        if command.op == "show":
            try:
                self._show(command)
            except Exception as error:
                print(f"Load failed: {str(error)[:LOG_CHARS]}", file=sys.stderr, flush=True)
                self.emit(
                    PanelEvent(
                        event="error",
                        seq=command.seq,
                        panel=command.panel,
                        message=f"load: {error}",
                    )
                )
        elif command.op == "release":
            self._release(command)
        else:
            self._quit(command)

    def owner_closed(self, panel: FloatingPanel):
        """Reports that the owner closed `panel` while it showed command `panel.seq`.

        When `panel` is still the task's panel, the helper drops its view and page and the event
        carries the content rectangle it had.
        """
        frame = self._drop(panel.task) if self._panels.get(panel.task) is panel else []
        self.emit(PanelEvent(event="closed", seq=panel.seq, panel=panel.task, frame=frame))

    def quit_app(self):
        """Orders every panel out and ends the helper's run loop."""
        for panel in self._panels.values():
            panel.orderOut_(None)
        AppHelper.stopEventLoop()

    def emit(self, event: PanelEvent):
        """Writes one event to the command stream as one JSON line."""
        self._out.write(event.model_dump_json() + "\n")
        self._out.flush()

    def _compiled(self, rules: Any, error: Any):
        if error is not None:
            self._rules_error = str(error)
            print(f"Rule compile failed: {str(error)[:LOG_CHARS]}", file=sys.stderr, flush=True)
            rules = None
        self._content = PanelContent(rules)
        self.emit(PanelEvent(event="ready", seq=0, displays=len(NSScreen.screens())))

    def _show(self, command: PanelCommand):
        if command.kind == "web" and self._rules_error:
            raise ValueError(f"the network block failed to compile ({self._rules_error})")
        panel = self._panels.get(command.panel)
        on_screen = panel is not None and panel.isVisible()
        if not NSScreen.screens() and not on_screen:
            self.emit(
                PanelEvent(
                    event="error", seq=command.seq, panel=command.panel, message="no_display"
                )
            )
            return
        created = panel is None
        if created:
            panel = self._new_panel(command.panel, command.frame)
        frame = panel.contentView().frame()
        try:
            if command.kind in ("web", "picture"):
                view, guard = self._content.web(command.file, command.root, frame)
                panel.guard = guard
                info = os.stat(command.file)
                stamp = (info.st_mtime_ns, info.st_size)
                fits = (created and not command.frame) or (not created and stamp != panel.stamp)
                guard.on_size = self._fitter(command.panel, panel) if fits else None
                panel.stamp = stamp
            else:
                view = self._content.model(command.file, frame)
        except Exception:
            if created:
                del self._panels[command.panel]
            raise
        panel.setContentView_(view)
        panel.setTitle_(command.title)
        panel.seq = command.seq
        panel.orderFrontRegardless()
        if not on_screen and not panel.isVisible():
            self._drop(command.panel)
            self.emit(
                PanelEvent(
                    event="error", seq=command.seq, panel=command.panel, message="no_display"
                )
            )
            return
        self.emit(PanelEvent(event="shown", seq=command.seq, panel=command.panel))

    def _fitter(self, task: str, panel: FloatingPanel) -> Callable[[float], None]:
        def fit(ratio: float):
            visibles = [rect_tuple(item.visibleFrame()) for item in NSScreen.screens()]
            x, y, w, h = fit_frame(
                rect_tuple(panel.contentRectForFrameRect_(panel.frame())), ratio, visibles
            )
            panel.setFrame_display_(panel.frameRectForContentRect_(NSMakeRect(x, y, w, h)), True)
            print(f"Panel {task} fitted to {w:.0f} x {h:.0f}", file=sys.stderr, flush=True)

        return fit

    def _new_panel(self, task: str, frame: list[float]) -> FloatingPanel:
        location = NSEvent.mouseLocation()
        screen = next(
            (item for item in NSScreen.screens() if NSPointInRect(location, item.frame())),
            NSScreen.mainScreen(),
        )
        slot = self._slot()
        visibles = [rect_tuple(item.visibleFrame()) for item in NSScreen.screens()]
        x, y, w, h = self._frame(frame, rect_tuple(screen.visibleFrame()), slot, visibles)
        panel = FloatingPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, w, h), MASK, NSBackingStoreBuffered, False
        )
        panel.setFloatingPanel_(True)
        panel.setLevel_(NSFloatingWindowLevel)
        panel.setHidesOnDeactivate_(False)
        panel.setCollectionBehavior_(BEHAVIOUR)
        panel.setBecomesKeyOnlyIfNeeded_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setContentMinSize_(NSMakeSize(MIN_WIDTH, MIN_HEIGHT))
        panel.task = task
        panel.seq = 0
        panel.slot = slot
        panel.stamp = None
        panel.on_close = self.owner_closed
        self._panels[task] = panel
        return panel

    def _frame(
        self,
        frame: list[float],
        visible: tuple[float, float, float, float],
        slot: int,
        visibles: list[tuple[float, float, float, float]],
    ) -> tuple[float, float, float, float]:
        if frame:
            x, y, w, h = frame
            return clamp_frame((x, y, w, h), visibles)
        return panel_frame(visible, self._ratio, self._area, slot)

    def _slot(self) -> int:
        return free_slot({panel.slot for panel in self._panels.values()})

    def _drop(self, task: str) -> list[float]:
        panel = self._panels.pop(task, None)
        if panel is None:
            return []
        frame = list(rect_tuple(panel.contentRectForFrameRect_(panel.frame())))
        panel.orderOut_(None)
        panel.guard = None
        panel.close()
        return frame

    def _release(self, command: PanelCommand):
        frame = self._drop(command.panel)
        self.emit(
            PanelEvent(event="hidden", seq=command.seq, panel=command.panel, frame=frame)
        )

    def _quit(self, command: PanelCommand):
        self.emit(PanelEvent(event="bye", seq=command.seq))
        self.quit_app()


def main():
    """Starts the panel helper on the AppKit run loop."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    out = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    ratio, area = float(sys.argv[1]), float(sys.argv[2])
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    host = PanelHost(out, ratio, area)
    threading.Thread(target=host.read, args=(sys.stdin,), daemon=True).start()
    threading.Thread(target=host.watch, args=(os.getppid(),), daemon=True).start()
    host.start(sys.argv[3])
    AppHelper.runEventLoop()


if __name__ == "__main__":
    main()
