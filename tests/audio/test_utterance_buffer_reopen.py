import numpy as np

from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.audio.utterance_buffer import UtteranceBuffer


def block(value: float) -> np.ndarray:
    return np.full(BLOCK_SIZE, value, dtype=np.float32)


def test_reopen_keeps_the_retained_audio():
    buffer = UtteranceBuffer(300, 20.0)
    buffer.push(block(1.0), 0.0)
    buffer.begin("U-1")
    buffer.clear()
    retained = np.array([0.1, 0.2, 0.3], dtype=np.float32)
    buffer.reopen("U-2", retained, 100.0)
    assert buffer.utterance_id == "U-2"
    assert buffer.start_ts == 100.0
    assert np.array_equal(buffer.audio(), retained)


def test_blocks_after_reopen_extend_the_retained_audio():
    retained = np.array([0.4, 0.5], dtype=np.float32)
    buffer = UtteranceBuffer(300, 20.0)
    buffer.reopen("U-2", retained, 50.0)
    buffer.push(block(2.0), 50.0 + len(retained) / SAMPLE_RATE)
    audio = buffer.audio()
    assert len(audio) == len(retained) + BLOCK_SIZE
    assert audio[0] == 0.4
    assert audio[-1] == 2.0
