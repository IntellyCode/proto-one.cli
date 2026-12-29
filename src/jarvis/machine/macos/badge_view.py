import AppKit
import objc

from jarvis.machine.macos.badge_dots import DOT_D, Dot

WIDTH = 44.0
HEIGHT = 22.0
INK = (14 / 255, 15 / 255, 17 / 255, 0.9)
BRASS = (201 / 255, 162 / 255, 39 / 255)


class BadgeView(AppKit.NSView):
    """Draws the badge: a dark pill with a faint brass rim and the dots set in `dots`.

    A press anywhere in the view moves the window, so the badge can be dragged.
    """

    def initWithFrame_(self, frame):
        self = objc.super(BadgeView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.dots: list[Dot] = []
        return self

    def isOpaque(self) -> bool:
        return False

    def mouseDownCanMoveWindow(self) -> bool:
        return True

    def acceptsFirstMouse_(self, event) -> bool:
        return True

    def drawRect_(self, rect):
        bounds = self.bounds()
        width, height = bounds.size.width, bounds.size.height
        pill = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            AppKit.NSInsetRect(bounds, 0.5, 0.5), height / 2 - 0.5, height / 2 - 0.5
        )
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*INK).setFill()
        pill.fill()
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*BRASS, 0.35).setStroke()
        pill.setLineWidth_(1.0)
        pill.stroke()
        for dot in self.dots:
            AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*BRASS, dot.alpha).setFill()
            frame = AppKit.NSMakeRect(
                width / 2 + dot.dx - DOT_D / 2,
                height / 2 - dot.height / 2,
                DOT_D,
                dot.height,
            )
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                frame, DOT_D / 2, DOT_D / 2
            ).fill()
