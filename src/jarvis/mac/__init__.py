from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.mac.mac import Mac

__all__ = ["Mac"]


def __getattr__(name: str):
    if name == "Mac":
        from jarvis.mac.mac import Mac

        return Mac
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
