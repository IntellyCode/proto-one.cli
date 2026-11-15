from typing import Any

from jarvis.mac.field_target import FieldTarget

AX_TIMEOUT_S = 2.0
MANUAL = "AXManualAccessibility"
CODE_EDITORS = frozenset(
    {
        "com.microsoft.VSCode",
        "com.todesktop.230313mzl4w4u92",
        "dev.zed.Zed",
        "com.sublimetext.4",
        "com.jetbrains.pycharm",
        "com.jetbrains.intellij",
    }
)
ELECTRON = frozenset(
    {
        "com.google.Chrome",
        "com.google.Chrome.canary",
        "org.chromium.Chromium",
        "com.microsoft.edgemac",
        "com.brave.Browser",
        "company.thebrowser.Browser",
        "com.microsoft.VSCode",
        "com.todesktop.230313mzl4w4u92",
        "com.tinyspeck.slackmacgap",
        "com.hnc.Discord",
        "notion.id",
        "md.obsidian",
        "com.figma.Desktop",
        "com.openai.codex",
    }
)
ELECTRON_PREFIX = "com.electron."
AX_ACCESS = (
    "Accessibility is off for the terminal app that runs the assistant; the owner turns it on in "
    "System Settings, Privacy & Security, Accessibility."
)


class FieldFinder:
    """Reads the focused element of the front app through accessibility.

    `trusted()` tells whether the Accessibility grant is in place. `find(pid, bundle_id)` opens
    the app's accessibility element, reads its title and focused element, and asks an Electron
    app for its tree through `AXManualAccessibility` when the first read finds no element. Role
    and subrole are read from the focused element; title, description and role description are
    read only for the apps of `CODE_EDITORS`, and `label` joins them. `value(element)` reads an
    element's text, and every call is blocking.
    """

    def __init__(self, ax: Any):
        self._ax = ax

    def trusted(self) -> bool:
        """Returns whether the Accessibility grant is in place."""
        return bool(self._ax.AXIsProcessTrusted())

    def find(self, pid: int, bundle_id: str) -> FieldTarget:
        """Returns the focused element of the app `pid`, or an empty target when none has focus."""
        ax = self._ax
        app = ax.AXUIElementCreateApplication(pid)
        ax.AXUIElementSetMessagingTimeout(app, AX_TIMEOUT_S)
        name = self._attribute(app, ax.kAXTitleAttribute) or bundle_id
        element = self._attribute(app, ax.kAXFocusedUIElementAttribute)
        if element is None and (bundle_id in ELECTRON or bundle_id.startswith(ELECTRON_PREFIX)):
            ax.AXUIElementSetAttributeValue(app, MANUAL, True)
            element = self._attribute(app, ax.kAXFocusedUIElementAttribute)
        if element is None:
            return FieldTarget(
                app=name,
                pid=pid,
                bundle_id=bundle_id,
                element=None,
                role="",
                subrole="",
                known=False,
                label="",
                settable=False,
                value=None,
            )
        role_error, role = ax.AXUIElementCopyAttributeValue(element, ax.kAXRoleAttribute, None)
        subrole_error, subrole = ax.AXUIElementCopyAttributeValue(
            element, ax.kAXSubroleAttribute, None
        )
        absent = (ax.kAXErrorSuccess, ax.kAXErrorNoValue, ax.kAXErrorAttributeUnsupported)
        error, settable = ax.AXUIElementIsAttributeSettable(
            element, ax.kAXSelectedTextAttribute, None
        )
        names = (ax.kAXTitleAttribute, ax.kAXDescriptionAttribute, ax.kAXRoleDescriptionAttribute)
        values = (
            self._attribute(element, name)
            for name in names if bundle_id in CODE_EDITORS
        )
        return FieldTarget(
            app=name,
            pid=pid,
            bundle_id=bundle_id,
            element=element,
            role=role or "",
            subrole=subrole or "",
            known=role_error == ax.kAXErrorSuccess and subrole_error in absent,
            label=" ".join(value for value in values if isinstance(value, str) and value),
            settable=error == ax.kAXErrorSuccess and bool(settable),
            value=self.value(element),
        )

    def value(self, element: Any) -> str | None:
        """Returns the element's text, or None when it reads as something else."""
        text = self._attribute(element, self._ax.kAXValueAttribute)
        return text if isinstance(text, str) else None

    def _attribute(self, element: Any, name: str) -> Any:
        error, value = self._ax.AXUIElementCopyAttributeValue(element, name, None)
        return value if error == self._ax.kAXErrorSuccess else None
