import os
import traceback
from collections.abc import Callable
from typing import Any

import sounddevice as sd


class StreamGuard:
    """Ends the audio helper with an error report when its stream stops before `close`.

    `callback` runs the wrapped callback; an exception it raises is recorded and aborts the
    stream with `sounddevice.CallbackAbort`. `finished` is the stream's `finished_callback`: when
    it runs before `close`, it calls `report` with the recorded traceback (or a note that the
    stream ended) and calls `leave(1)`. Each stream of the helper has its own guard.
    """

    def __init__(
        self,
        callback: Callable[..., None],
        report: Callable[[str], None],
        leave: Callable[[int], None] = os._exit,
    ):
        self._callback = callback
        self._report = report
        self._leave = leave
        self._failure = ""
        self._closing = False

    def callback(self, *args: Any) -> None:
        """Runs the wrapped callback."""
        try:
            self._callback(*args)
        except Exception:
            self._failure = traceback.format_exc()
            raise sd.CallbackAbort from None

    def finished(self) -> None:
        """Reports an unplanned end of the stream and leaves the process."""
        if self._closing:
            return
        self._report(self._failure or "audio stream ended")
        self._leave(1)

    def close(self) -> None:
        """Marks the coming end of the stream as planned."""
        self._closing = True
