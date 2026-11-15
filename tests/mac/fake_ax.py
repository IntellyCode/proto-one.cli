# ruff: noqa: N802, N815
from typing import Any

ABSENT = -25212


class FakeElement:
    """An accessibility element holding a dict of attributes and whether it takes typed text."""

    def __init__(
        self,
        attrs: dict[str, Any] | None = None,
        pid: int = 0,
        takes_text: bool = False,
        write_error: int = 0,
    ):
        self.attrs = attrs or {}
        self.pid = pid
        self.takes_text = takes_text
        self.write_error = write_error


class FakeAx:
    """Stand-in for the ApplicationServices module, answering from plain elements."""

    kAXErrorSuccess = 0
    kAXFocusedUIElementAttribute = "AXFocusedUIElement"
    kAXSelectedTextAttribute = "AXSelectedText"
    kAXValueAttribute = "AXValue"

    def __init__(self, trusted: bool = True):
        self.trusted = trusted
        self.applications: dict[int, FakeElement] = {}
        self.timeout = None
        self.writes: list[tuple[FakeElement, str, Any]] = []

    def AXIsProcessTrusted(self):
        """Returns whether the Accessibility grant is in place."""
        return self.trusted

    def AXUIElementCreateApplication(self, pid):
        """Returns the app element of `pid`, made on the first read."""
        return self.applications.setdefault(pid, FakeElement(pid=pid))

    def AXUIElementSetMessagingTimeout(self, element, seconds):
        """Records the messaging timeout."""
        self.timeout = seconds

    def AXUIElementCopyAttributeValue(self, element, name, _):
        """Returns the element's attribute, or an absent-attribute error under `name`."""
        if name in element.attrs:
            return self.kAXErrorSuccess, element.attrs[name]
        return ABSENT, None

    def AXUIElementSetAttributeValue(self, element, name, value):
        """Records the write and appends it to the element's text when it takes text."""
        self.writes.append((element, name, value))
        if name == self.kAXSelectedTextAttribute and element.takes_text:
            element.attrs[self.kAXValueAttribute] = (
                element.attrs.get(self.kAXValueAttribute, "") + value
            )
        return element.write_error
