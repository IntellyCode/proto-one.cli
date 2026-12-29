from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.memory.memory_store import MemoryStore

__all__ = ["MemoryStore"]


def __getattr__(name: str):
    if name == "MemoryStore":
        from jarvis.memory.memory_store import MemoryStore

        return MemoryStore
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
