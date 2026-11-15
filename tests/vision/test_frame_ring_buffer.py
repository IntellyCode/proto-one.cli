import numpy as np
import pytest

from jarvis.vision.frame_ring_buffer import FrameRingBuffer

T0 = 1_762_400_000.0


def filled(seconds: float, fps: int = 20, shape=(720, 1280, 3)) -> FrameRingBuffer:
    buffer = FrameRingBuffer()
    for i in range(int(seconds * fps) + 1):
        buffer.push(np.full(shape, i % 256, dtype=np.uint8), T0 + i / fps)
    return buffer


def test_frames_are_spaced_and_newest_last():
    frames = filled(6.0, shape=(8, 8, 3)).recent(4, 0.5)
    assert [f.ts - T0 for f in frames] == pytest.approx([4.5, 5.0, 5.5, 6.0])


def test_caps_at_eight_frames_and_covers_five_seconds():
    buffer = filled(10.0, shape=(8, 8, 3))
    frames = buffer.recent(20, 0.25)
    assert len(frames) == 8
    assert frames[-1].ts - frames[0].ts == pytest.approx(1.75)
    oldest = buffer.recent(20, 4.5)
    assert len(oldest) == 2 and oldest[-1].ts - oldest[0].ts >= 4.5


def test_downscales_long_side_to_768_and_freezes_pixels():
    frame = filled(0.0).recent(1, 0.5)[0]
    assert frame.rgb.shape == (432, 768, 3) and frame.rgb.dtype == np.uint8
    with pytest.raises(ValueError):
        frame.rgb[0, 0, 0] = 1
