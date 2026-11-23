"""Helper processes: start, spec, ready, events, restart, close."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.helpers.helper import Helper

__all__ = ["Helper"]


def __getattr__(name: str):
    if name == "Helper":
        from jarvis.helpers.helper import Helper

        return Helper
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
