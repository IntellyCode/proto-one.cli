from collections.abc import Callable
from typing import Any


class SpanClosingStream:
    """An input stream whose `stop` runs `on_stop` once the wrapped stream has stopped.

    Every other attribute is the wrapped stream's.
    """

    def __init__(self, stream: Any, on_stop: Callable[[], None]) -> None:
        self._stream = stream
        self._on_stop = on_stop

    def stop(self) -> None:
        """Stops the wrapped stream, then runs `on_stop`."""
        self._stream.stop()
        self._on_stop()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)
