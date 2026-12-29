from typing import Protocol


class PermissionsPort(Protocol):
    """The system permissions the switched-on features need, read without a prompt."""

    def check(self) -> dict[str, bool]:
        """Returns the granted state of each checkable permission, keyed by its name."""
        ...

    def automation_apps(self) -> list[str]:
        """Returns the apps whose control the system asks about at their first use."""
        ...
