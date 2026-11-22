# ruff: noqa: N802

import numpy as np
import sounddevice
from loguru import logger

from jarvis.audio import avfaudio
from jarvis.audio.tap_input_stream import TapInputStream

RATE = 48000.0
FRAMES = 1024


class FakeNode:
    """An input node that records its tap and lets the test fire it."""

    def __init__(self):
        self.tap: tuple[int, int, object, object] | None = None
        self.removed: list[int] = []

    def installTapOnBus_bufferSize_format_block_(self, bus, size, fmt, block):
        """Records the tap and its block."""
        self.tap = (bus, size, fmt, block)

    def removeTapOnBus_(self, bus):
        """Records the removed bus."""
        self.removed.append(bus)


def source_buffer(value: float = 0.5) -> object:
    """Returns a 48 kHz mono buffer of `FRAMES` frames filled with `value`."""
    fmt = avfaudio.AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(RATE, 1)
    buffer = avfaudio.AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(fmt, FRAMES)
    buffer.setFrameLength_(FRAMES)
    avfaudio.channel(buffer)[:] = value
    return buffer


def test_start_installs_a_1024_frame_tap_on_bus_zero():
    node = FakeNode()
    TapInputStream(node, RATE, lambda *args: None).start()
    bus, size, fmt, _ = node.tap
    assert (bus, size, fmt) == (0, 1024, None)


def test_stop_removes_the_tap_and_close_leaves_it_removed():
    node = FakeNode()
    stream = TapInputStream(node, RATE, lambda *args: None)
    stream.start()
    stream.stop()
    stream.close()
    assert node.removed == [0]


def test_a_tap_buffer_delivers_channel_zero_resampled_to_16_khz():
    node = FakeNode()
    delivered = []
    TapInputStream(node, RATE, lambda *args: delivered.append(args)).start()
    block = node.tap[3]
    source = source_buffer(0.5)
    for _ in range(8):
        block(source, None)
    total = sum(frames for _, frames, _, _ in delivered)
    assert 2300 <= total <= int(8 * FRAMES / 3)
    samples = np.concatenate([indata[:, 0] for indata, _, _, _ in delivered])
    assert abs(float(np.median(samples)) - 0.5) < 0.01


def test_a_chunk_delivers_an_indata_frames_status_callback():
    node = FakeNode()
    delivered = []
    TapInputStream(node, RATE, lambda *args: delivered.append(args)).start()
    block = node.tap[3]
    source = source_buffer(0.5)
    for _ in range(8):
        block(source, None)
    for indata, frames, time_info, status in delivered:
        assert indata.shape == (frames, 1)
        assert indata.dtype == np.float32
        assert time_info is None
        assert isinstance(status, sounddevice.CallbackFlags)


def test_two_buffers_log_the_microphone_tap_line_once():
    node = FakeNode()
    messages: list[str] = []
    sink = logger.add(messages.append, level="INFO", format="{message}")
    try:
        TapInputStream(node, RATE, lambda *args: None).start()
        block = node.tap[3]
        block(source_buffer(0.5), None)
        block(source_buffer(0.5), None)
    finally:
        logger.remove(sink)
    taps = [line.strip() for line in messages if line.startswith("Microphone tap:")]
    assert taps == ["Microphone tap: 1 channels at 48000.0 Hz, channel 0 RMS 0.5000"]


def test_the_first_chunk_resamples_to_nothing_and_delivers_nothing():
    node = FakeNode()
    delivered = []
    TapInputStream(node, RATE, lambda *args: delivered.append(args)).start()
    node.tap[3](source_buffer(0.5), None)
    assert delivered == []


def test_a_tap_buffer_after_stop_delivers_nothing_and_raises_nothing():
    node = FakeNode()
    delivered = []
    stream = TapInputStream(node, RATE, lambda *args: delivered.append(args))
    stream.start()
    block = node.tap[3]
    stream.stop()
    block(source_buffer(0.5), None)
    assert delivered == []
