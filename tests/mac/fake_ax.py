# ruff: noqa: N802, N815
from typing import Any

MANUAL = "AXManualAccessibility"
ABSENT = -25212


class FakeElement:
    """An accessibility element holding a dict of attributes and the names it takes."""

    def __init__(
        self,
        attrs: dict[str, Any] | None = None,
        settable: set[str] | None = None,
        pid: int = 0,
        takes_text: bool = False,
        builds_tree: bool = False,
        focused: "FakeElement | None" = None,
        settable_error: int = 0,
        write_error: int = 0,
    ):
        self.attrs = attrs or {}
        self.settable = settable or set()
        self.pid = pid
        self.takes_text = takes_text
        self.builds_tree = builds_tree
        self.focused = focused
        self.settable_error = settable_error
        self.write_error = write_error
        self.read_errors: dict[str, int] = {}


class FakeAx:
    """Stand-in for the ApplicationServices module, answering from plain elements."""

    kAXErrorSuccess = 0
    kAXErrorNoValue = -25212
    kAXErrorAttributeUnsupported = -25205
    kAXFocusedUIElementAttribute = "AXFocusedUIElement"
    kAXTitleAttribute = "AXTitle"
    kAXRoleAttribute = "AXRole"
    kAXSubroleAttribute = "AXSubrole"
    kAXSelectedTextAttribute = "AXSelectedText"
    kAXValueAttribute = "AXValue"
    kAXDescriptionAttribute = "AXDescription"
    kAXRoleDescriptionAttribute = "AXRoleDescription"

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
        """Returns the element's attribute, or an error when it holds none under `name`."""
        if name in element.read_errors:
            return element.read_errors[name], None
        if name in element.attrs:
            return self.kAXErrorSuccess, element.attrs[name]
        return ABSENT, None

    def AXUIElementIsAttributeSettable(self, element, name, _):
        """Returns whether the element takes a write to `name`."""
        return element.settable_error, name in element.settable

    def AXUIElementSetAttributeValue(self, element, name, value):
        """Records the write and applies it to the element's text or its tree."""
        self.writes.append((element, name, value))
        if name == self.kAXSelectedTextAttribute and element.takes_text:
            element.attrs[self.kAXValueAttribute] = (
                element.attrs.get(self.kAXValueAttribute, "") + value
            )
        if name == MANUAL and element.builds_tree and element.focused is not None:
            element.attrs[self.kAXFocusedUIElementAttribute] = element.focused
        return element.write_error
