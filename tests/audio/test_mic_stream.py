import numpy as np
import pytest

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


def test_stop_closes_a_stream_that_failed_to_start_once():
    FailingStream.calls.clear()
    mic = MicStream(None, lambda block, ts: None, FailingStream)
    with pytest.raises(RuntimeError, match="failed to start"):
        mic.start()
    mic.stop()
    mic.stop()
    assert FailingStream.calls == ["stop", "close"]


class RecordingStream:
    """`sd.InputStream` that records its callback in `callbacks`."""

    callbacks: list = []

    def __init__(self, **kwargs):
        RecordingStream.callbacks.append(kwargs["callback"])

    def start(self):
        """Does nothing."""

    def stop(self):
        """Does nothing."""

    def close(self):
        """Does nothing."""


def test_1600_frame_callbacks_emit_blocks_32_ms_apart_and_carry_the_remainder():
    blocks: list[tuple[np.ndarray, float]] = []
    RecordingStream.callbacks.clear()
    mic = MicStream(None, lambda block, ts: blocks.append((block, ts)), RecordingStream)
    mic.start()
    first = np.arange(1600, dtype=np.float32).reshape(-1, 1)
    RecordingStream.callbacks[0](first, 1600, None, None)
    second = np.arange(1600, 3200, dtype=np.float32).reshape(-1, 1)
    RecordingStream.callbacks[0](second, 1600, None, None)
    mic.stop()

    assert [len(block) for block, _ in blocks] == [512] * 6
    assert blocks[3][0][0] == 1536
    for earlier, later in (
        (blocks[0], blocks[1]),
        (blocks[1], blocks[2]),
        (blocks[3], blocks[4]),
        (blocks[4], blocks[5]),
    ):
        assert later[1] - earlier[1] == pytest.approx(0.032, abs=1e-6)


def test_stop_clears_the_pending_remainder():
    blocks: list[tuple[np.ndarray, float]] = []
    RecordingStream.callbacks.clear()
    mic = MicStream(None, lambda block, ts: blocks.append((block, ts)), RecordingStream)
    mic.start()
    first = np.arange(1600, dtype=np.float32).reshape(-1, 1)
    RecordingStream.callbacks[0](first, 1600, None, None)
    mic.stop()
    mic.start()
    RecordingStream.callbacks[1](np.full((512, 1), 7.0, dtype=np.float32), 512, None, None)
    mic.stop()

    assert len(blocks) == 4
    assert blocks[3][0].tolist() == [7.0] * 512
