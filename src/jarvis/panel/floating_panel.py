# ruff: noqa: N802
from AppKit import NSPanel


class FloatingPanel(NSPanel):
    """A panel whose close button and Esc order it out and report the owner's close.

    `on_close` (a Python attribute set by the host) receives the panel; `task` and `seq` name
    the task and the command whose content it shows, and `slot` is its place in the cascade.
    """

    def performClose_(self, sender):
        """Orders the panel out and reports the owner's close."""
        self.orderOut_(None)
        self.on_close(self)

    def cancelOperation_(self, sender):
        """Orders the panel out on Esc."""
        self.performClose_(sender)

    def canBecomeKeyWindow(self):
        """Reports that a click makes the panel key for Esc and the page's keys."""
        return True
