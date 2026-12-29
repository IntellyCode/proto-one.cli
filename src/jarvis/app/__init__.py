from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.app.jarvis_app import JarvisApp

__all__ = ["JarvisApp"]


def __getattr__(name: str):
    if name == "JarvisApp":
        from jarvis.app.jarvis_app import JarvisApp

        return JarvisApp
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
