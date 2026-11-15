import numpy as np

from jarvis.audio import avfaudio

RATE = 48000.0


def pcm_buffer(frames: int = 16) -> object:
    """Returns a 48 kHz mono `AVAudioPCMBuffer` of `frames` frames."""
    fmt = avfaudio.AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(RATE, 1)
    buffer = avfaudio.AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(fmt, frames)
    buffer.setFrameLength_(frames)
    return buffer


def test_the_error_arguments_are_registered_as_out_parameters():
    engine = avfaudio.AVAudioEngine.startAndReturnError_.__metadata__()
    assert engine["arguments"][2]["type"].startswith(b"o")
    for name in ("AVAudioIONode", "AVAudioInputNode"):
        node = avfaudio._NAMESPACE[name].setVoiceProcessingEnabled_error_.__metadata__()
        assert node["arguments"][3]["type"].startswith(b"o")


def test_channel_is_a_float32_view_of_the_frame_length():
    values = avfaudio.channel(pcm_buffer(16))
    assert values.shape == (16,)
    assert values.dtype == np.float32


def test_a_write_through_channel_reads_back_from_the_buffer():
    buffer = pcm_buffer(16)
    avfaudio.channel(buffer)[:] = np.arange(16, dtype=np.float32)
    assert np.array_equal(avfaudio.channel(buffer), np.arange(16, dtype=np.float32))
