import pytest

from jarvis.audio import mic_stream
from jarvis.audio.mic_stream import MicStream


class FailingStream:
    """`sd.InputStream` whose `start` raises; records its stop and close in `calls`."""

    calls: list[str] = []

    def __init__(self, **kwargs):
        pass

    def start(self):
        """Raises `RuntimeError`."""
        raise RuntimeError("stream failed to start")

    def stop(self):
        """Records the stop."""
        FailingStream.calls.append("stop")

    def close(self):
        """Records the close."""
        FailingStream.calls.append("close")


def test_stop_closes_a_stream_that_failed_to_start_once(monkeypatch):
    FailingStream.calls.clear()
    monkeypatch.setattr(mic_stream.sd, "InputStream", FailingStream)
    mic = MicStream(None, lambda block, ts: None)
    with pytest.raises(RuntimeError, match="failed to start"):
        mic.start()
    mic.stop()
    mic.stop()
    assert FailingStream.calls == ["stop", "close"]


def test_stop_before_start_does_nothing():
    mic = MicStream(None, lambda block, ts: None)
    mic.stop()
    mic.stop()
