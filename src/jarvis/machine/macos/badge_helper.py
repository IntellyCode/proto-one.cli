"""The badge's own process: a floating panel that draws the recording state Jarvis sends."""

import threading
import time
from pathlib import Path

import AppKit
import Foundation
import objc

from jarvis.helpers.helper_channel import HelperChannel
from jarvis.machine.macos.badge_dots import SETTLE_S, BadgeDots
from jarvis.machine.macos.badge_feed import BadgeFeed
from jarvis.machine.macos.badge_place import BadgePlace, Frame
from jarvis.machine.macos.badge_view import HEIGHT, WIDTH, BadgeView

FPS = 30.0
ATTACK = 0.5
RELEASE = 0.15


class BadgePanel(AppKit.NSPanel):
    """A panel that never becomes the key or main window, so it takes no focus."""

    def canBecomeKeyWindow(self) -> bool:
        return False

    def canBecomeMainWindow(self) -> bool:
        return False


class BadgeDriver(AppKit.NSObject):
    """Shows, animates and hides the panel from the feed, and keeps its position.

    A timer at `FPS` reads the feed: `recording`, `finishing` and `pasted` show the panel without
    activating Jarvis, `pasted` hides it after `SETTLE_S` seconds, and `hidden` hides it. The
    level eases up by `ATTACK` and down by `RELEASE` of the gap each frame. Every move of the
    panel is kept inside the visible frame and saved through `BadgePlace`.
    """

    def initWithFeed_place_(self, feed: BadgeFeed, place: BadgePlace):
        self = objc.super(BadgeDriver, self).init()
        if self is None:
            return None
        self.feed = feed
        self.place = place
        self.dots = BadgeDots()
        self.level = 0.0
        self.shown = False
        origin = place.origin(_frames())
        frame = AppKit.NSMakeRect(origin[0], origin[1], WIDTH, HEIGHT)
        style = AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel
        panel = BadgePanel.alloc().initWithContentRect_styleMask_backing_defer_(
            frame, style, AppKit.NSBackingStoreBuffered, False
        )
        panel.setLevel_(AppKit.NSStatusWindowLevel)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setHidesOnDeactivate_(False)
        panel.setMovableByWindowBackground_(True)
        panel.setFloatingPanel_(True)
        panel.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
            | AppKit.NSWindowCollectionBehaviorIgnoresCycle
        )
        self.view = BadgeView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, WIDTH, HEIGHT))
        panel.setContentView_(self.view)
        self.panel = panel
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, "moved:", AppKit.NSWindowDidMoveNotification, panel
        )
        return self

    def moved_(self, note):
        origin = self.panel.frame().origin
        kept = self.place.save((origin.x, origin.y), _frames())
        if (kept[0], kept[1]) != (origin.x, origin.y):
            self.panel.setFrameOrigin_(AppKit.NSMakePoint(*kept))

    def tick_(self, timer):
        snapshot = self.feed.snapshot()
        age = time.monotonic() - snapshot.since
        gap = snapshot.level - self.level
        self.level += gap * (ATTACK if gap > 0 else RELEASE)
        if snapshot.state == "hidden" or (snapshot.state == "pasted" and age >= SETTLE_S):
            if self.shown:
                self.panel.orderOut_(None)
                self.shown = False
            return
        if snapshot.state == "recording":
            self.view.dots = self.dots.recording(self.level, age)
        elif snapshot.state == "finishing":
            self.view.dots = self.dots.finishing(age)
        else:
            self.view.dots = self.dots.pasted(age / SETTLE_S)
        self.view.setNeedsDisplay_(True)
        if not self.shown:
            self.panel.orderFrontRegardless()
            self.shown = True


def _frames() -> list[Frame]:
    """Returns the visible frames of the screens, the main screen first."""
    screens = list(AppKit.NSScreen.screens())
    return [
        (f.origin.x, f.origin.y, f.size.width, f.size.height)
        for f in (screen.visibleFrame() for screen in screens)
    ]


def _read_stdin(channel: HelperChannel, feed: BadgeFeed):
    for line in channel.lines():
        feed.read(line)
    AppKit.NSApp.performSelectorOnMainThread_withObject_waitUntilDone_("terminate:", None, False)


def main():
    """Runs the badge until Jarvis closes its end of the pipe."""
    channel = HelperChannel()
    spec = channel.read_spec()
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    feed = BadgeFeed()
    place = BadgePlace(Path(spec["position_file"]), (WIDTH, HEIGHT))
    driver = BadgeDriver.alloc().initWithFeed_place_(feed, place)
    Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        1.0 / FPS, driver, "tick:", None, True
    )
    channel.ready()
    threading.Thread(target=_read_stdin, args=(channel, feed), daemon=True).start()
    app.run()


if __name__ == "__main__":
    main()
