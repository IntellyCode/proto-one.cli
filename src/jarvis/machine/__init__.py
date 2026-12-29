"""What differs by computer: the `Machine` record and its drivers."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.machine.machine import Machine

__all__ = ["Machine"]


def __getattr__(name: str):
    if name == "Machine":
        from jarvis.machine.machine import Machine

        return Machine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
