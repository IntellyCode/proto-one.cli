from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.personality.personality import Personality

__all__ = ["Personality"]


def __getattr__(name: str):
    if name == "Personality":
        from jarvis.personality.personality import Personality

        return Personality
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
