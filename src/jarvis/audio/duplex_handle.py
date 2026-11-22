from collections.abc import Callable


class DuplexHandle:
    """One side of a `DuplexAudio`, shaped like the stream its caller opens.

    The player holds the output handle and `MicStream` the input handle. `start` registers the
    caller's callback and opens the shared audio when it is closed, `stop` unregisters the
    callback, and `close` stops the handle and lets the shared audio close once both handles
    have closed.
    """

    def __init__(
        self,
        start: Callable[[], None],
        stop: Callable[[], None],
        close: Callable[[], None],
    ) -> None:
        self._start = start
        self._stop = stop
        self._close = close
        self._closed = False

    def start(self) -> None:
        """Registers the callback and opens the shared audio when it is closed."""
        self._start()

    def stop(self) -> None:
        """Unregisters the callback."""
        self._stop()

    def close(self) -> None:
        """Unregisters the callback and releases this side of the shared audio, once."""
        if self._closed:
            return
        self._closed = True
        self._stop()
        self._close()
