import os
from datetime import datetime, timedelta

from jarvis.app.log_rotation import MEGABYTE, LogRotation


class FakeFile:
    """An open log file: the rotation reads its name and its position."""

    def __init__(self, path, position: int):
        self.name = str(path)
        self._position = position

    def tell(self) -> int:
        """Returns the position of the file's end."""
        return self._position


class FakeMessage(str):
    """A formatted log line carrying its record time, as loguru passes it."""

    def __new__(cls, text: str, when: datetime):
        """Returns the line `text` stamped at `when`."""
        message = super().__new__(cls, text)
        message.record = {"time": when}
        return message


def test_a_message_that_passes_the_size_limit_rotates(tmp_path):
    path = tmp_path / "jarvis.log"
    path.write_text("")
    rotation = LogRotation(file_mb=1)
    line = FakeMessage("x" * 100, datetime.now())
    assert not rotation(line, FakeFile(path, MEGABYTE - 200))
    assert rotation(line, FakeFile(path, MEGABYTE - 50))


def test_a_new_local_day_rotates_at_the_first_message_of_that_day(tmp_path):
    path = tmp_path / "debug.log"
    path.write_text("")
    rotation = LogRotation(file_mb=50)
    today = datetime.now()
    assert not rotation(FakeMessage("a", today), FakeFile(path, 0))
    assert rotation(FakeMessage("b", today + timedelta(days=1)), FakeFile(path, 1))


def test_a_file_last_written_on_an_earlier_day_rotates_at_its_first_message(tmp_path):
    path = tmp_path / "jarvis.log"
    path.write_text("old\n")
    old = datetime.now().timestamp() - 3 * 86_400
    os.utime(path, (old, old))
    rotation = LogRotation(file_mb=50)
    assert rotation(FakeMessage("new", datetime.now()), FakeFile(path, 4))
