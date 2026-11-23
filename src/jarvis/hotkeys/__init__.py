"""Global keyboard shortcuts for interrupt and mute."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.hotkeys.global_keys import GlobalKeys

__all__ = ["GlobalKeys"]


def __getattr__(name: str):
    if name == "GlobalKeys":
        from jarvis.hotkeys.global_keys import GlobalKeys

        return GlobalKeys
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
