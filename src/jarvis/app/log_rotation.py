import os
from datetime import date

MEGABYTE = 1024**2


class LogRotation:
    """The rotation rule of one log file: its size, or the local date changing.

    Loguru calls the instance with each message and the open file. The file rotates when the
    message would take it past `file_mb`, and when the message's local date differs from the day
    the file was last written on. A file last written on an earlier day rotates at its first
    message.
    """

    def __init__(self, file_mb: int):
        self._limit = file_mb * MEGABYTE
        self._day: date | None = None

    def __call__(self, message, file) -> bool:
        """Returns whether the file rotates before `message` is written."""
        day = message.record["time"].date()
        if self._day is None:
            self._day = date.fromtimestamp(os.path.getmtime(file.name))
        rotates = self._day != day or file.tell() + len(message) > self._limit
        self._day = day
        return rotates
