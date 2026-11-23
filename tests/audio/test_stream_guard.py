import pytest
import sounddevice as sd

from jarvis.audio.stream_guard import StreamGuard


def test_a_callback_that_raises_aborts_the_stream_and_the_end_reports_the_error():
    left: list[int] = []
    reports: list[str] = []

    def broken(*args):
        raise ValueError("boom")

    guard = StreamGuard(broken, reports.append, leave=left.append)
    with pytest.raises(sd.CallbackAbort):
        guard.callback()
    guard.finished()
    assert left == [1]
    assert "boom" in reports[0]


def test_a_stream_that_ends_after_close_leaves_the_process_alone():
    left: list[int] = []
    reports: list[str] = []
    guard = StreamGuard(lambda *args: None, reports.append, leave=left.append)
    guard.close()
    guard.finished()
    assert left == [] and reports == []
